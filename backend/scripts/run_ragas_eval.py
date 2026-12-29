"""RAGAS evaluation of consultation answers on the reviewed 30-sample dataset.

Two steps, so scoring can be repeated without re-running consultations:

    uv run --extra eval python scripts/run_ragas_eval.py --collect          # run the graph, write collected.jsonl
    uv run --extra eval python scripts/run_ragas_eval.py --score DIR        # score DIR/collected.jsonl

Search-method comparison (same dataset, same answer model; only retrieval changes):

    ... --collect --retrieval vector|graph|hybrid      # hybrid = production search, no patch
    ... --collect --top-k 5|10|20 --rerank on|off      # review pool size / skip the LLM review
    ... --summarize DIR                                # rebuild summaries from saved judge scores
    ... --compare DIR [DIR ...]                        # per-domain table grouped by retrieval mode

Collection runs the production consultation graph in-process with the Graph E2E
read-only synthetic profile/memory stores: no HTTP server, no DB or profile writes.
Each sample is one turn (`user_input` with its `profile_view`). Reference answers and
reference IDs are never passed to the graph; they are read only when scoring.

`retrieved_contexts` are the candidates the product/policy search agents returned in
that run, rendered with the same text builder as `reference_contexts`
(scripts/build_ragas_dataset.py), so retrieved and reference contexts are comparable.
`calculation_contexts` are the Fund agent's completed calculations in the same run.
The answer is written from both, so faithfulness is judged against both; the context
metrics compare retrieval with the reference and use the search candidates only.

Aggregation follows data/evaluation/ragas/README.md: metrics that compare against the
reference answer report the multi_valid samples separately and exclude them from the
headline mean.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import mean
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DATASET = REPO / 'data/evaluation/ragas/ragas_dataset_v1.jsonl'
BUILDER = REPO / 'scripts/build_ragas_dataset.py'
OUT = REPO / 'data/evaluation/ragas/results'
EMBEDDING_MODEL = 'text-embedding-3-small'
# ragas defaults to 1024 output tokens; long consultation answers truncate the judge's statement lists.
JUDGE_MAX_TOKENS = int(os.getenv('RAGAS_JUDGE_MAX_TOKENS', '8192'))
SEARCH_AGENTS = ('product', 'policy')
ANSWERED = {'completed', 'partial'}

# Metric name -> (needs reference answer, needs retrieved contexts)
METRICS = {
    'faithfulness': (False, True),
    'answer_relevancy': (False, False),
    'context_precision': (True, True),
    'context_recall': (True, True),
    'context_entity_recall': (True, True),
    'answer_correctness': (True, False),
}
REFERENCE_METRICS = [m for m, (ref, _) in METRICS.items() if ref]

# Ceiling: the same metric scored on the reference itself (reference answer as the response,
# reference_contexts as the retrieval). Some metrics stay well below 1 even then (Korean
# embedding similarity, number formats in entity matching); the ceiling shows that limit.
CEILINGS = {
    'answer_relevancy': lambda s: dict(user_input=s['user_input'], response=s['reference']),
    'context_entity_recall': lambda s: dict(reference=s['reference'], retrieved_contexts=s['reference_contexts']),
}

RETRIEVAL_MODES = ('hybrid', 'graph', 'vector')
DEFAULT_TOP_K = 10  # agent.node_agents.search.engine.MAX_POOL in production
REVIEW_CUT_WARNINGS = ('REVIEW_POOL_TRIMMED_FOR_SIZE', 'REVIEW_TEXT_CLIPPED')
# Task success: basic = answered and an acceptable entity was retrieved;
# strict = basic and the answer agrees with the reference (answer_correctness >= threshold).
STRICT_CORRECTNESS = 0.5

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


# ---------------------------------------------------------------- shared helpers

def load_dataset(path=DATASET):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def load_builder():
    spec = importlib.util.spec_from_file_location('build_ragas_dataset', BUILDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bare_id(value, domain):
    """Search agents prefix candidate IDs with their domain; the dataset does not."""
    if not isinstance(value, str):
        return None
    prefix = domain + ':'
    return value[len(prefix):] if value.startswith(prefix) else value


def candidate_refs(records):
    """Candidates the search agents returned, in call order, without duplicates.

    `records` are the graph's agent invocations ({'agent', 'output'}). Fact lookups
    (mode=facts) return verified facts instead of candidates; their target IDs count.
    """
    refs, seen = [], set()
    for row in records:
        domain = row.get('agent')
        if domain not in SEARCH_AGENTS:
            continue
        data = (row.get('output') or {}).get('data') or {}
        items = []
        for c in data.get('candidates') or []:
            if not isinstance(c, dict):
                continue
            raw = (c.get('product_id') if domain == 'product' else c.get('policy_id')) or c.get('candidate_id') \
                or (c.get('ref') or {}).get('candidate_id')
            # The candidate carries the rate options the answer is written from; the selected
            # option is set only when the search narrowed to one (named-product lookups do not).
            options = [o.get('rate_option_id') for o in (c.get('key_attributes') or {}).get('rate_options') or []
                       if isinstance(o, dict) and o.get('rate_option_id')]
            if not options and c.get('selected_rate_option_id'):
                options = [c['selected_rate_option_id']]
            items.append((bare_id(raw, domain), options, c.get('name'), c.get('institution_name')))
        # Fact lookups (named products/policies) return one verified fact per field; group them
        # per target so the rate options the answer quotes stay in that target's context.
        facts = {}
        for f in data.get('facts') or []:
            if not (isinstance(f, dict) and f.get('status') == 'verified'):
                continue
            fid = bare_id((f.get('entity_ref') or {}).get('id'), domain)
            if not fid:
                continue
            entry = facts.setdefault(fid, {'options': [], 'name': None, 'institution': None})
            if f.get('field') == 'rate_options' and isinstance(f.get('value'), list):
                entry['options'] += [o['rate_option_id'] for o in f['value'] if isinstance(o, dict) and o.get('rate_option_id')]
            elif f.get('field') == 'product_name' or f.get('field') == 'policy_name':
                entry['name'] = f.get('value')
            elif f.get('field') == 'institution_name':
                entry['institution'] = f.get('value')
        items += [(fid, e['options'], e['name'], e['institution']) for fid, e in facts.items()]
        for cid, options, name, inst in items:
            if cid and cid not in seen:
                seen.add(cid)
                refs.append({'domain': domain, 'id': cid, 'rate_option_ids': options, 'name': name, 'institution': inst})
    return refs


def render_contexts(refs, catalog):
    """Same text form as reference_contexts. IDs outside the dataset catalog keep a minimal line."""
    contexts, unmapped = [], []
    for ref in refs:
        if ref['domain'] == 'product' and ref['id'] in catalog.products:
            rates = [r for r in ref.get('rate_option_ids') or [] if r in catalog.rates]
            contexts.append(catalog.product_context(ref['id'], rates))
        elif ref['domain'] == 'policy' and ref['id'] in catalog.policies:
            contexts.append(catalog.policy_context(ref['id']))
        else:
            unmapped.append(ref['id'])
            label = ' '.join(x for x in (ref.get('institution'), ref.get('name')) if x) or ref['id']
            contexts.append(f"[{ref['domain']}] {label} | 데이터셋 카탈로그(기준월) 밖의 후보")
    return contexts, unmapped


def _scalar(value):
    return isinstance(value, (int, float, str)) and not isinstance(value, bool)


def calculation_contexts(records, names=None):
    """One line per completed Fund calculation: tool, candidate, inputs, scalar results, assumptions."""
    names = names or {}
    lines = []
    for row in records:
        if row.get('agent') != 'fund':
            continue
        data = (row.get('output') or {}).get('data') or {}
        evidence = data.get('calculation_evidence') or {}
        for calc in data.get('calculations') or []:
            if not isinstance(calc, dict) or calc.get('status') != 'completed':
                continue
            inputs = (evidence.get(calc.get('evidence_ref')) or {}).get('inputs') or {}
            result = calc.get('data') or {}
            cands = []
            for p in calc.get('provenance') or []:
                cands += [p['candidate_ref']] if p.get('candidate_ref') else []
                cands += list(p.get('candidate_refs') or [])
            label = ', '.join(dict.fromkeys(names.get(c, c) for c in cands))
            parts = [f"[calculation] {calc.get('tool')}" + (f' ({label})' if label else '')]
            parts.append('입력 ' + ', '.join(f'{k}={v}' for k, v in inputs.items() if _scalar(v)))
            parts.append('결과 ' + ', '.join(f'{k}={v}' for k, v in result.items() if _scalar(v)))
            assumptions = [a for a in result.get('assumptions') or [] if isinstance(a, str)]
            if assumptions:
                parts.append('가정 ' + '; '.join(assumptions))
            line = ' | '.join(parts)
            if line not in lines:
                lines.append(line)
    return lines


def candidate_names(records):
    """Search candidate ref -> 'institution name' so calculation lines name the product they are about."""
    names = {}
    for row in records:
        if row.get('agent') not in SEARCH_AGENTS:
            continue
        for c in ((row.get('output') or {}).get('data') or {}).get('candidates') or []:
            if not isinstance(c, dict):
                continue
            label = ' '.join(x for x in (c.get('institution_name'), c.get('name')) if x)
            for key in (c.get('candidate_id'), (c.get('ref') or {}).get('candidate_id'), c.get('product_id'), c.get('policy_id')):
                if isinstance(key, str) and label:
                    names[key] = label
    return names


def id_hits(retrieved_ids, sample):
    acceptable = set(sample.get('acceptable_entity_ids') or [])
    reference = list(sample.get('reference_entity_ids') or [])
    got = set(retrieved_ids)
    return {
        'hit': bool(got & acceptable),
        'reference_id_recall': (len(got & set(reference)) / len(reference)) if reference else None,
    }


def _avg(values):
    values = [v for v in values if isinstance(v, (int, float)) and not math.isnan(v)]
    return (round(mean(values), 4), len(values)) if values else (None, 0)


def aggregate(rows, prices=None):
    """Headline and breakdowns. Reference metrics exclude multi_valid samples from the headline."""
    scored = [r for r in rows if r['scored']]
    single = [r for r in scored if not r['multi_valid']]
    multi = [r for r in scored if r['multi_valid']]

    def block(group):
        out = {}
        for m in METRICS:
            source = [r for r in group if not r['multi_valid']] if m in REFERENCE_METRICS else group
            out[m] = _avg([r['scores'].get(m) for r in source])
            if m in CEILINGS:
                out[m + '_ceiling'] = _avg([(r.get('ceilings') or {}).get(m) for r in source])
        out['search_hit_rate'] = _avg([float(r['hit']) for r in group])
        return out

    summary = {
        'samples': len(rows),
        'answered': len(scored),
        'not_answered': [{'sample_id': r['sample_id'], 'status': r['status'], 'error': r.get('error')}
                         for r in rows if not r['scored']],
        'overall': block(scored),
        'multi_valid_reference_metrics': {m: _avg([r['scores'].get(m) for r in multi]) for m in REFERENCE_METRICS},
        'multi_valid_ceilings': {m: _avg([(r.get('ceilings') or {}).get(m) for r in multi])
                                 for m in CEILINGS if m in REFERENCE_METRICS},
        'by_domain': {d: block([r for r in scored if r['domain'] == d]) for d in sorted({r['domain'] for r in scored})},
        'by_retrieval_path': {p: block([r for r in scored if r['retrieval_path'] == p])
                              for p in sorted({r['retrieval_path'] for r in scored})},
        'counts': {'single_valid_answered': len(single), 'multi_valid_answered': len(multi)},
        'task_success': task_success(rows),
        'operations': operations(rows, prices),
        'task_success_by_domain': {d: task_success([r for r in rows if r['domain'] == d])
                                   for d in sorted({r['domain'] for r in rows})},
        'operations_by_domain': {d: operations([r for r in rows if r['domain'] == d], prices)
                                 for d in sorted({r['domain'] for r in rows})},
    }
    return summary


def task_success(rows):
    """Share of all samples (unanswered count as failures).

    basic: answered and an acceptable entity was retrieved. strict: basic and answer_correctness
    >= STRICT_CORRECTNESS; multi_valid samples are left out of strict because their reference is
    one of several valid answers.
    """
    def basic(r):
        return bool(r['scored'] and r['hit'])

    def strict(r):
        value = r['scores'].get('answer_correctness')
        return basic(r) and value is not None and value >= STRICT_CORRECTNESS
    single = [r for r in rows if not r['multi_valid']]
    return {'basic': _avg([float(basic(r)) for r in rows]),
            'strict': _avg([float(strict(r)) for r in single]),
            'strict_threshold': STRICT_CORRECTNESS}


def percentile(values, q):
    """Linear interpolation between closest ranks; None for no values."""
    values = sorted(v for v in values if isinstance(v, (int, float)))
    if not values:
        return None
    k = (len(values) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return round(values[lo] + (values[hi] - values[lo]) * (k - lo), 2)


def row_cost(usage, prices):
    """USD for one sample from observed tokens. prices: per 1M tokens {'input','output','embedding'}."""
    if not usage or not prices:
        return None
    outputs = usage.get('observed_output_tokens_by_role') or {}
    total = 0.0
    for role, tokens in (usage.get('tokens_by_role') or {}).items():
        if 'embedding' in role:
            total += tokens * prices['embedding']
        else:
            out = outputs.get(role, 0)
            total += (tokens - out) * prices['input'] + out * prices['output']
    return total / 1_000_000


def operations(rows, prices=None):
    """Latency and token cost per consultation, over every collected sample."""
    elapsed = [r.get('elapsed_seconds') for r in rows]
    usages = [r.get('usage') for r in rows if r.get('usage')]
    complete = [u for u in usages if u.get('total_tokens') is not None]
    costs = [row_cost(u, prices) for u in usages]
    return {
        'latency_p50_seconds': percentile(elapsed, 0.5),
        'latency_p95_seconds': percentile(elapsed, 0.95),
        'latency_mean_seconds': _avg(elapsed)[0],
        'tokens_mean': _avg([u.get('observed_tokens') for u in usages])[0],
        'output_tokens_mean': _avg([sum((u.get('observed_output_tokens_by_role') or {}).values()) for u in usages])[0],
        'cost_usd_mean': _avg([c for c in costs if c is not None])[0],
        'usage_samples': len(usages),
        'usage_complete_samples': len(complete),
        'prices_per_1m_tokens': prices,
        # Hits per LLM review (Top-K actually seen) and samples whose review was cut for size.
        'reviewed_hits_mean': _avg([v['reviewed'] for r in rows for v in r.get('reviews') or []])[0],
        'review_cut_samples': sum(bool(r.get('review_cut')) for r in rows),
    }


# ---------------------------------------------------------------- collection

_COMPILE_LOCK = threading.Lock()


def _compile(bindings, as_of, review_log=None, rerank=True):
    """Compile under a lock: the search agents' date and review hook are set for this graph only."""
    from agent.node_agents.search.engine import SearchAgent
    original = SearchAgent.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.today = lambda: as_of
        if review_log is not None:
            self.selector = review_wrapper(self.selector, review_log, rerank)

    with _COMPILE_LOCK, patch.object(SearchAgent, '__init__', init):
        return bindings.compile_graph()


# ---------------------------------------------------------------- retrieval modes (evaluation only)
#
# hybrid  production search, unchanged.
# graph   policies by keyword search over the graph and its region relations only: no embedding
#         channel. Products unchanged (production product search is already a structured scan
#         of the graph: filters on rate options, then rate order).
# vector  policies by the base searcher's pure ANN path (no keyword channel, no keyword fallback).
#         Products by an in-memory embedding index, one chunk per rate option, ranked by cosine
#         similarity alone: no structured filter, no rate sort, only the requested product type.
#
# Named-target fact lookups run the same code in every mode. These patches live in this
# process only; nothing is written to Neo4j. Product chunk vectors are cached in the OS temp dir.

_PRODUCT_QUERY = ContextVar('ragas_product_query', default=None)


def _metric_value(value):
    return value.get('value') if isinstance(value, dict) else value


def product_chunk(hit, option, catalog=None):
    """Text embedded for one rate option: the catalog text the RAGAS contexts use, else the hit's fields."""
    if catalog is not None:
        try:
            return catalog.product_context(hit['source_id'], [option['rate_option_id']])
        except KeyError:
            pass
    attrs = hit.get('key_attributes') or {}
    kinds = ' '.join(str(option[k]) for k in ('rate_type', 'saving_type', 'repayment_type') if option.get(k))
    rates = ' '.join(f'{label} {_metric_value(option[k])}%' for k, label in
                     (('base_rate', '기본'), ('max_rate', '최고'), ('min_rate', '최저')) if option.get(k) is not None)
    term = _metric_value(option.get('term_months'))
    text = (f"[{hit['category']}] {attrs.get('institution_name') or ''} {hit.get('name') or ''} | "
            f"{f'{term}개월 ' if term else ''}{kinds} {rates}")
    if attrs.get('join_method'):
        text += f" | 가입방법 {attrs['join_method']}"
    return ' '.join(text.split())


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _rate_options(hit):
    return [o for o in (hit.get('key_attributes') or {}).get('rate_options') or []
            if isinstance(o, dict) and isinstance(o.get('rate_option_id'), str) and o['rate_option_id']]


def rank_products_by_vector(hits, spec, query_vector, vector_of):
    """Order products by their best-matching rate option chunk; same return shape as filter_and_order.

    Each product keeps only its most similar option, as filter_and_order keeps the option that
    satisfies the filters. Only the requested product type is kept; nothing else is filtered.
    """
    kinds = spec.get('product_types') or []
    ranked = []
    for hit in hits:
        options = _rate_options(hit)
        if (kinds and hit['category'] not in kinds) or not options:
            continue
        score, _, best = min(((cosine(query_vector, vector_of(hit, o)), o['rate_option_id'], o) for o in options),
                             key=lambda x: (-x[0], x[1]))
        h = deepcopy(hit)
        h['selected_rate_option_id'] = best['rate_option_id']
        if best.get('disclosure_id'):
            h['disclosure_id'] = best['disclosure_id']
        h['key_attributes']['rate_options'] = [best]
        h['_rank_key'] = (-score,)
        ranked.append(h)
    ranked.sort(key=lambda h: (h['_rank_key'], h['source_id']))
    return ranked, 0, 0


def _openai_embeddings(texts):
    from openai import OpenAI
    response = OpenAI().embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [d.embedding for d in response.data]


class EmbeddingCache:
    """Chunk vectors persisted outside the repository; query vectors kept in memory only."""

    def __init__(self, path=None, embed=None):
        self.path = Path(path or Path(tempfile.gettempdir()) / f'ragas_eval_product_chunks_{EMBEDDING_MODEL}.json')
        self._embed = embed or _openai_embeddings
        self.lock = threading.Lock()
        try:
            self.vectors = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.vectors = {}
        self.queries = {}

    @staticmethod
    def key(text):
        return hashlib.sha256(text.encode('utf-8')).hexdigest()[:32]

    def _fill(self, store, texts):
        missing = [t for t in dict.fromkeys(texts) if self.key(t) not in store]
        for i in range(0, len(missing), 256):
            batch = missing[i:i + 256]
            store.update({self.key(t): [round(x, 6) for x in v] for t, v in zip(batch, self._embed(batch))})
        return missing

    def chunks(self, texts):
        with self.lock:
            if self._fill(self.vectors, texts):
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps(self.vectors), encoding='utf-8')
                tmp.replace(self.path)
            return [self.vectors[self.key(t)] for t in texts]

    def query(self, text):
        with self.lock:
            self._fill(self.queries, [text])
            return self.queries[self.key(text)]


def vector_filter_and_order(original, cache, catalog=None):
    """Replace product filtering/ordering inside the base product search; policies pass through."""
    def run(hits, spec, domain, **kwargs):
        query = _PRODUCT_QUERY.get()
        if domain != 'product' or not query:
            return original(hits, spec, domain, **kwargs)
        kinds = spec.get('product_types') or []
        pairs = [(h, o) for h in hits if not kinds or h['category'] in kinds for o in _rate_options(h)]
        vectors = dict(zip(((h['source_id'], o['rate_option_id']) for h, o in pairs),
                           cache.chunks([product_chunk(h, o, catalog) for h, o in pairs])))
        return rank_products_by_vector(hits, spec, cache.query(query),
                                       lambda h, o: vectors[(h['source_id'], o['rate_option_id'])])
    return run


def _search_query(request):
    return (request['search_spec'].get('semantic_query') or request.get('objective') or '').strip()


def vector_products(self, request):
    """Full product scan (no keyword pre-filter), ordered by vector_filter_and_order."""
    import agent.node_agents.search.neo4j_searcher as base
    token = _PRODUCT_QUERY.set(_search_query(request))
    try:
        return base.Neo4jSearcher._products(self, request)
    finally:
        _PRODUCT_QUERY.reset(token)


def vector_policies(self, request):
    """The base searcher's ANN-only policy path: no keyword channel and no keyword fallback."""
    import agent.node_agents.search.neo4j_searcher as base
    spec = {**request['search_spec'], 'semantic_query': _search_query(request)}
    return base.Neo4jSearcher._policies(self, {**request, 'search_spec': spec})


def graph_policies(self, request):
    """Keyword search over the graph only. Without keywords, use the same public words the
    production empty-result fallback derives from the semantic query."""
    from agent.node_agents.search.retrieval import _fallback_words, _keywords
    spec = request['search_spec']
    terms = _keywords(spec, 'policy')
    # Housing boost words only reorder keyword matches; they are not match terms.
    if not (terms['required'] or terms['preferred']):
        words = _fallback_words(_search_query(request))
        if not words:
            return [], False, False, ['RAGAS_GRAPH_NO_KEYWORDS']
        prior = spec.get('retrieval') or {}
        spec = {**spec, 'retrieval': {**prior, 'strategy': 'keyword',
                                      'keywords': {**(prior.get('keywords') or {}), 'preferred': words}}}
    return self._policy_lexical({**request, 'search_spec': spec}, 'keyword')


@contextmanager
def retrieval_mode(mode, catalog=None, cache=None):
    if mode not in RETRIEVAL_MODES:
        raise ValueError(f'unknown retrieval mode: {mode}')
    with ExitStack() as stack:
        if mode != 'hybrid':
            import agent.node_agents.search.neo4j_searcher as base
            from agent.node_agents.search.retrieval import Phase2Neo4jSearcher
            if mode == 'graph':
                stack.enter_context(patch.object(Phase2Neo4jSearcher, '_policies', graph_policies))
            else:
                stack.enter_context(patch.object(Phase2Neo4jSearcher, '_policies', vector_policies))
                stack.enter_context(patch.object(Phase2Neo4jSearcher, '_products', vector_products))
                stack.enter_context(patch.object(base, 'filter_and_order',
                                                 vector_filter_and_order(base.filter_and_order,
                                                                         cache or EmbeddingCache(), catalog)))
        yield


@contextmanager
def review_pool(top_k):
    """How many ranked search hits go to the LLM review (production MAX_POOL = 10)."""
    from agent.node_agents.search import engine
    if not 1 <= top_k <= 50:
        raise ValueError('top_k must be between 1 and 50')
    with patch.object(engine, 'MAX_POOL', top_k):
        yield


def passthrough_decision(context):
    """Selector stand-in without the LLM: keep the search order and take the first candidates.

    Hits already marked ineligible by structured checks are skipped (the engine would drop
    them anyway). No text condition is judged, so later validation leaves them needs_check.
    """
    limit = context.get('candidate_limit') or 0
    chosen = [{'source_id': h['source_id'], 'reason': '검색 순위 상위 후보 (LLM 검토 생략)', 'review_checks': []}
              for h in context.get('hits') or []
              if (h.get('eligibility') or {}).get('status') != 'ineligible'][:limit]
    return {'mode': 'recommendations' if chosen else 'no_match', 'selected': chosen, 'needed_fields': []}


def review_wrapper(selector, log, rerank=True):
    """Record how many hits each review saw; with rerank off, skip the LLM review."""
    def review(context):
        log.append({'domain': context.get('domain'), 'reviewed': len(context.get('hits') or []),
                    'candidate_limit': context.get('candidate_limit')})
        return selector(context) if rerank else passthrough_decision(context)
    return review


def _usage_budget(audit):
    """Production budget whose HTTP responses are read through UsageAudit (as the Graph E2E does)."""
    from agent.graph.execution_policy import ExecutionBudget
    from agent_test.common.evaluation_budget import graph_budget

    class UsageBudget(ExecutionBudget):
        def observe_response(self, role, response):
            return audit.observe(role, response)

    return graph_budget(UsageBudget)


def collect_one(sample, as_of, catalog, rerank=True):
    from agent.dev_evaluation.local_trace import run_graph
    from agent_test.e2e.graph_checks import pending
    from agent_test.e2e.graph_evaluator import BindingAudit, EmptyMemory, SyntheticProfileDB, _ports
    from api.consultation_followup_final import prepare_turn
    from api.consultation_sessions import ConsultationSessions

    owner = uuid4()
    db, memory = SyntheticProfileDB(owner, sample.get('profile_view') or {}), EmptyMemory(owner)
    bindings = BindingAudit(None)
    reviews = []
    graph = _compile(bindings, as_of, reviews, rerank)
    from agent_test.e2e.usage import UsageAudit
    audit = UsageAudit()
    budget = _usage_budget(audit)
    start = perf_counter()
    row = {'sample_id': sample['sample_id'], 'status': 'error', 'answer': '', 'error': None}
    try:
        with ConsultationSessions().checkout(str(owner), None) as session:
            state, _ = prepare_turn(session, sample['user_input'], budget=budget)
            ports = _ports(owner, db, memory, state, session, [])
            config = {'configurable': {'supervisor_ports': ports, 'execution_budget': budget}}
            result = run_graph(graph.invoke, state, config, source='ragas_eval')
        report = result.get('workflow_report') or {}
        response = report.get('response') or {}
        row['status'] = report.get('status') or 'unknown'
        row['answer'] = response.get('answer') or ''
        row['pending_fields'] = [q.get('fields') for q in pending(result)]
        row['report'] = {'error_code': report.get('error_code') or response.get('error_code'),
                         'tasks': [{k: t.get(k) for k in ('task_id', 'agent', 'status', 'error_code')}
                                   for t in report.get('tasks') or [] if isinstance(t, dict)]}
    except Exception as exc:  # recorded, not raised: one failure must not stop the run
        row['error'] = f'{type(exc).__name__}: {exc}'[:300]
    row['agents'] = [{'agent': r.get('agent'), 'status': (r.get('output') or {}).get('status'),
                      'candidates': len(((r.get('output') or {}).get('data') or {}).get('candidates') or []),
                      'facts': len(((r.get('output') or {}).get('data') or {}).get('facts') or []),
                      'warnings': ((r.get('output') or {}).get('warnings') or [])[:5], 'error_type': r.get('error_type')}
                     for r in bindings.records]
    refs = candidate_refs(bindings.records)
    contexts, unmapped = render_contexts(refs, catalog)
    calls = budget.report().get('llm_calls')
    row.update(retrieved=refs, retrieved_ids=[r['id'] for r in refs], retrieved_contexts=contexts,
               calculation_contexts=calculation_contexts(bindings.records, candidate_names(bindings.records)),
               unmapped_ids=unmapped, llm_calls=calls, usage=audit.report(calls or 0),
               reviews=reviews, review_cut=review_cut(bindings.records),
               elapsed_seconds=round(perf_counter() - start, 2))
    return row


def review_cut(records):
    """True when a search review was shortened to fit the LLM input limit."""
    return any(w in REVIEW_CUT_WARNINGS for r in records
               for w in ((r.get('output') or {}).get('warnings') or []))


def _warm_imports():
    """First imports are not thread-safe across this package's lazy modules; do them once up front."""
    import agent.dev_evaluation.local_trace  # noqa: F401
    import agent.graph.runtime  # noqa: F401
    import agent_test.e2e.graph_evaluator  # noqa: F401
    import api.consultation_followup_final  # noqa: F401
    import api.consultation_sessions  # noqa: F401
    import importlib
    # Legacy aliases under agent/supervisor/.compat replace themselves in sys.modules on
    # first import; a second thread importing concurrently gets the bare alias and fails.
    for shim in sorted((BACKEND / 'agent/supervisor/.compat').glob('*.py')):
        if shim.stem != '__init__':
            importlib.import_module(f'agent.supervisor.{shim.stem}')


def collect(samples, out_dir, workers, as_of, mode='hybrid', top_k=DEFAULT_TOP_K, rerank=True):
    _warm_imports()
    catalog = load_builder().Catalog()
    with retrieval_mode(mode, catalog), review_pool(top_k):
        return _collect(samples, out_dir, workers, as_of, catalog, rerank)


def _collect(samples, out_dir, workers, as_of, catalog, rerank=True):
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / 'collected.jsonl'
    lock = threading.Lock()

    def task(sample):
        row = collect_one(sample, as_of, catalog, rerank)
        with lock:
            with path.open('a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
            print(f"[collect] {row['sample_id']} status={row['status']} contexts={len(row['retrieved_contexts'])} "
                  f"calculations={len(row['calculation_contexts'])} "
                  f"{row['elapsed_seconds']}s{' ERROR ' + row['error'] if row['error'] else ''}", flush=True)
        return row

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(task, samples))


# ---------------------------------------------------------------- scoring

def _metric_objects(model):
    from openai import AsyncOpenAI
    from ragas.embeddings import embedding_factory
    from ragas.llms import llm_factory
    from ragas.metrics import collections as m

    client = AsyncOpenAI()
    llm = llm_factory(model, client=client, max_tokens=JUDGE_MAX_TOKENS)
    emb = embedding_factory('openai', model=EMBEDDING_MODEL, client=client)
    return {
        'faithfulness': m.Faithfulness(llm=llm),
        'answer_relevancy': m.AnswerRelevancy(llm=llm, embeddings=emb),
        'context_precision': m.ContextPrecisionWithReference(llm=llm),
        'context_recall': m.ContextRecall(llm=llm),
        'context_entity_recall': m.ContextEntityRecall(llm=llm),
        'answer_correctness': m.AnswerCorrectness(llm=llm, embeddings=emb),
    }


def grounding_contexts(row):
    """What the answer was written from: search candidates and Fund calculations."""
    return list(row['retrieved_contexts']) + list(row.get('calculation_contexts') or [])


def metric_inputs(name, sample, row):
    q, a, ref, ctx = sample['user_input'], row['answer'], sample['reference'], row['retrieved_contexts']
    return {
        'faithfulness': dict(user_input=q, response=a, retrieved_contexts=grounding_contexts(row)),
        'answer_relevancy': dict(user_input=q, response=a),
        'context_precision': dict(user_input=q, reference=ref, retrieved_contexts=ctx),
        'context_recall': dict(user_input=q, retrieved_contexts=ctx, reference=ref),
        'context_entity_recall': dict(reference=ref, retrieved_contexts=ctx),
        'answer_correctness': dict(user_input=q, response=a, reference=ref),
    }[name]


async def score_rows(samples, collected, model, concurrency):
    metrics = _metric_objects(model)
    by_id = {s['sample_id']: s for s in samples}
    sem = asyncio.Semaphore(concurrency)

    async def ceiling(name, sample):
        async with sem:
            try:
                return float((await metrics[name].ascore(**CEILINGS[name](sample))).value)
            except Exception:
                return None

    async def one(name, sample, row):
        _, needs_ctx = METRICS[name]
        available = grounding_contexts(row) if name == 'faithfulness' else row['retrieved_contexts']
        if needs_ctx and not available:
            # Nothing retrieved: retrieval metrics are 0; faithfulness is undefined.
            return name, (None if name == 'faithfulness' else 0.0), 'no_retrieved_contexts'
        async with sem:
            try:
                result = await metrics[name].ascore(**metric_inputs(name, sample, row))
                return name, float(result.value), None
            except Exception as exc:
                return name, None, f'{type(exc).__name__}: {exc}'[:200]

    rows = []
    for row in collected:
        sample = by_id[row['sample_id']]
        answered = row['status'] in ANSWERED and bool(row['answer'].strip()) and not row.get('error')
        out = {'sample_id': row['sample_id'], 'domain': sample['domain'], 'retrieval_path': sample['retrieval_path'],
               'multi_valid': bool(sample.get('multi_valid')), 'status': row['status'], 'error': row.get('error'),
               'scored': answered, 'scores': {}, 'ceilings': {}, 'score_notes': {}, **id_hits(row['retrieved_ids'], sample),
               'elapsed_seconds': row.get('elapsed_seconds'), 'llm_calls': row.get('llm_calls'), 'usage': row.get('usage'),
               'reviews': row.get('reviews'), 'review_cut': row.get('review_cut')}
        rows.append((out, sample, row))
    jobs = [one(name, sample, row) for out, sample, row in rows if out['scored'] for name in METRICS]
    ceiling_jobs = [ceiling(name, sample) for out, sample, _ in rows if out['scored'] for name in CEILINGS]
    gathered = await asyncio.gather(*jobs, *ceiling_jobs)
    results, ceiling_results = iter(gathered[:len(jobs)]), iter(gathered[len(jobs):])
    for out, _, _ in rows:
        if not out['scored']:
            continue
        for _ in METRICS:
            name, value, note = next(results)
            out['scores'][name] = value
            if note:
                out['score_notes'][name] = note
        for name in CEILINGS:
            out['ceilings'][name] = next(ceiling_results)
    return [out for out, _, _ in rows]


def merge_runs(runs):
    """Average each sample's judge scores over repeated scoring runs of the same collection.

    LLM-judged metrics vary between runs (context precision most). A score missing in a run
    (judge error) is left out of that sample's mean rather than counted as zero.
    """
    merged = []
    for rows in zip(*runs):
        base = {**rows[0], 'scores': {}, 'ceilings': {}, 'score_notes': {}}
        for key in ('scores', 'ceilings'):
            for m in rows[0][key]:
                values = [r[key].get(m) for r in rows if r[key].get(m) is not None]
                base[key][m] = mean(values) if values else None
        for i, r in enumerate(rows, 1):
            for m, note in r['score_notes'].items():
                base['score_notes'].setdefault(m, f'run{i}: {note}')
        merged.append(base)
    return merged


def write_scores(rows, summary, out_dir, meta):
    with (out_dir / 'scores.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['sample_id', 'domain', 'retrieval_path', 'multi_valid', 'status', 'scored', 'search_hit',
                    'reference_id_recall', *METRICS, *[m + '_ceiling' for m in CEILINGS],
                    'elapsed_seconds', 'llm_calls', 'tokens', 'notes'])
        for r in rows:
            w.writerow([r['sample_id'], r['domain'], r['retrieval_path'], r['multi_valid'], r['status'], r['scored'],
                        r['hit'], r['reference_id_recall'], *[r['scores'].get(m) for m in METRICS],
                        *[r['ceilings'].get(m) for m in CEILINGS],
                        r.get('elapsed_seconds'), r.get('llm_calls'), (r.get('usage') or {}).get('observed_tokens'),
                        '; '.join(f'{k}: {v}' for k, v in r['score_notes'].items()) or (r.get('error') or '')])
    (out_dir / 'summary.json').write_text(json.dumps({'meta': meta, **summary}, ensure_ascii=False, indent=2),
                                          encoding='utf-8')
    (out_dir / 'summary.md').write_text(render_summary(summary, meta, rows), encoding='utf-8')


def render_summary(summary, meta, rows):
    fmt = lambda pair: '-' if pair[0] is None else f'{pair[0]:.3f} (n={pair[1]})'

    def cell(block, m):
        ceil = block.get(m + '_ceiling')
        return fmt(block[m]) + (f', 상한 {ceil[0]:.3f}' if ceil and ceil[0] is not None else '')
    lines = [f"# RAGAS 평가 결과 {meta['run_id']}", '',
             f"- commit `{meta['commit']}` · 검색 설정 `{variant_label(variant(meta))}` · 채점 모델 `{meta['judge_model']}`"
             f" · 임베딩 `{meta['embedding_model']}` · ragas {meta['ragas_version']}",
             f"- 검색 기준일 {meta['as_of']} · 샘플 {summary['samples']}건 · 답변 {summary['answered']}건"
             f" · 채점 {meta.get('score_repeats', 1)}회 평균", '',
             '## 전체', '', '| 지표 | 점수 |', '|---|---|']
    lines += [f'| {m} | {cell(summary["overall"], m)} |' for m in METRICS]
    lines += [f'| search_hit_rate | {fmt(summary["overall"]["search_hit_rate"])} |', '']
    ts, ops = summary.get('task_success'), summary.get('operations')
    if ts and ops:
        num = lambda v, f='{:.2f}': '-' if v is None else f.format(v)
        lines += ['## 과제 성공률·지연·비용', '', '| 항목 | 값 |', '|---|---|',
                  f"| task_success (기본: 답변 + 정답 후보 검색) | {fmt(ts['basic'])} |",
                  f"| task_success (엄격: 기본 + answer_correctness ≥ {ts['strict_threshold']}) | {fmt(ts['strict'])} |",
                  f"| 지연 p50 / p95 (초) | {num(ops['latency_p50_seconds'])} / {num(ops['latency_p95_seconds'])} |",
                  f"| 상담 1건 평균 토큰 (출력) | {num(ops['tokens_mean'], '{:,.0f}')} ({num(ops['output_tokens_mean'], '{:,.0f}')}) |",
                  f"| 상담 1건 평균 비용 (USD) | {num(ops['cost_usd_mean'], '{:.4f}')} |",
                  f"| LLM 검토 1회당 후보 수 | {num(ops.get('reviewed_hits_mean'), '{:.1f}')} |",
                  f"| 검토 입력이 크기 제한으로 잘린 샘플 | {ops.get('review_cut_samples', '-')} |", '',
                  f"토큰 기록 샘플 {ops['usage_samples']}건. 엄격 기준은 multi_valid를 뺀 샘플로 계산했다. "
                  '임베딩 호출 토큰은 기록 대상이 아니다(질의당 수십 토큰).', '']
    if len(next(iter(summary.get('per_run_overall', {}).values()), [])) > 1:
        lines += ['## 회차별 전체 평균 (채점 편차)', '', '| 지표 | 회차별 | 최소~최대 |', '|---|---|---|']
        for m, vals in summary['per_run_overall'].items():
            ok = [v for v in vals if v is not None]
            lines.append(f"| {m} | {', '.join('-' if v is None else f'{v:.3f}' for v in vals)} | "
                         + (f'{min(ok):.3f}~{max(ok):.3f}' if ok else '-') + ' |')
        lines.append('')
    lines += [
              '정답 문장과 비교하는 지표(context_precision, context_recall, context_entity_recall, answer_correctness)는 '
              'multi_valid 6건을 빼고 집계했다.',
              '상한은 같은 지표를 정답 자체(정답 문장을 답변으로, 정답 근거를 검색 결과로)에 매긴 점수다.', '',
              '## multi_valid 6건 (정답 비교 지표)', '', '| 지표 | 점수 |', '|---|---|']
    mv = {**summary['multi_valid_reference_metrics'], **{m + '_ceiling': v for m, v in summary['multi_valid_ceilings'].items()}}
    lines += [f'| {m} | {cell(mv, m)} |' for m in summary['multi_valid_reference_metrics']]
    for title, key in (('도메인별', 'by_domain'), ('검색 경로별', 'by_retrieval_path')):
        groups = summary[key]
        lines += ['', f'## {title}', '', '| 지표 | ' + ' | '.join(groups) + ' |', '|---|' + '---|' * len(groups)]
        for m in [*METRICS, 'search_hit_rate']:
            lines.append(f'| {m} | ' + ' | '.join(cell(g, m) for g in groups.values()) + ' |')
    if summary['not_answered']:
        lines += ['', '## 답변 없음 (점수 제외)', ''] + [f"- {r['sample_id']}: {r['status']} {r['error'] or ''}".rstrip()
                                                    for r in summary['not_answered']]
    low = sorted((r for r in rows if r['scored']), key=lambda r: min((v for v in r['scores'].values() if v is not None), default=1))[:8]
    lines += ['', '## 점수가 낮은 샘플 (최저 지표 기준 8건)', '', '| 샘플 | 경로 | 최저 지표 |', '|---|---|---|']
    for r in low:
        worst = min(((k, v) for k, v in r['scores'].items() if v is not None), key=lambda kv: kv[1], default=('-', None))
        lines.append(f"| {r['sample_id']} | {r['retrieval_path']} | {worst[0]} {'' if worst[1] is None else f'{worst[1]:.3f}'} |")
    return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------- comparison across retrieval modes

COMPARE_ROWS = [
    ('faithfulness', lambda s, d: s['by_domain'].get(d, {}).get('faithfulness', (None,))[0]),
    ('answer_relevancy', lambda s, d: s['by_domain'].get(d, {}).get('answer_relevancy', (None,))[0]),
    ('context_precision', lambda s, d: s['by_domain'].get(d, {}).get('context_precision', (None,))[0]),
    ('context_recall', lambda s, d: s['by_domain'].get(d, {}).get('context_recall', (None,))[0]),
    ('context_entity_recall', lambda s, d: s['by_domain'].get(d, {}).get('context_entity_recall', (None,))[0]),
    ('answer_correctness', lambda s, d: s['by_domain'].get(d, {}).get('answer_correctness', (None,))[0]),
    ('search_hit_rate', lambda s, d: s['by_domain'].get(d, {}).get('search_hit_rate', (None,))[0]),
    ('task_success_basic', lambda s, d: (s.get('task_success_by_domain') or {}).get(d, {}).get('basic', (None,))[0]),
    ('task_success_strict', lambda s, d: (s.get('task_success_by_domain') or {}).get(d, {}).get('strict', (None,))[0]),
    ('latency_p50_seconds', lambda s, d: (s.get('operations_by_domain') or {}).get(d, {}).get('latency_p50_seconds')),
    ('latency_p95_seconds', lambda s, d: (s.get('operations_by_domain') or {}).get(d, {}).get('latency_p95_seconds')),
    ('tokens_mean', lambda s, d: (s.get('operations_by_domain') or {}).get(d, {}).get('tokens_mean')),
    ('cost_usd_mean', lambda s, d: (s.get('operations_by_domain') or {}).get(d, {}).get('cost_usd_mean')),
    ('reviewed_hits_mean', lambda s, d: (s.get('operations_by_domain') or {}).get(d, {}).get('reviewed_hits_mean')),
    ('review_cut_samples', lambda s, d: (s.get('operations_by_domain') or {}).get(d, {}).get('review_cut_samples')),
]


def variant(meta):
    """Collection settings: (retrieval, top_k, rerank). Older runs predate the options: production values."""
    return meta.get('retrieval', 'hybrid'), meta.get('top_k', DEFAULT_TOP_K), meta.get('rerank', True)


def variant_label(key):
    mode, top_k, rerank = key
    return f'{mode}/K{top_k}' + ('' if rerank else '/no-rerank')


def compare_summaries(summaries):
    """Mean of each scored run's per-domain figure, grouped by collection settings.

    Returns {domain: {label: {row: (mean, runs)}}}; a run without the figure is left out.
    """
    out = {}
    keys = sorted({variant(s['meta']) for s in summaries},
                  key=lambda k: (RETRIEVAL_MODES.index(k[0]), k[1], not k[2]))
    for d in sorted({d for s in summaries for d in s['by_domain']}):
        for key in keys:
            group = [s for s in summaries if variant(s['meta']) == key and d in s['by_domain']]
            if group:
                out.setdefault(d, {})[variant_label(key)] = {name: _avg([get(s, d) for s in group])
                                                             for name, get in COMPARE_ROWS}
    return out


def render_comparison(table, summaries):
    fmt = lambda pair: '-' if pair[0] is None else (f'{pair[0]:,.0f}' if pair[0] >= 100 else f'{pair[0]:.3f}') + f' ({pair[1]})'
    lines = ['# 검색 방식 비교', '',
             '각 칸은 수집 회차별 점수(회차마다 채점 반복 평균)의 평균이고, 괄호는 회차 수다. '
             '정답 비교 지표는 multi_valid 샘플을 뺐다.', '', '## 사용한 결과', '']
    lines += [f"- `{s['meta']['run_id']}` {variant_label(variant(s['meta']))} · 샘플 {s['samples']} · "
              f"채점 {s['meta'].get('score_repeats', 1)}회" for s in summaries]
    for domain, modes in table.items():
        lines += ['', f'## {domain}', '', '| 지표 | ' + ' | '.join(modes) + ' |', '|---|' + '---|' * len(modes)]
        for name, _ in COMPARE_ROWS:
            lines.append(f'| {name} | ' + ' | '.join(fmt(v[name]) for v in modes.values()) + ' |')
    return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------- entry

def _commit():
    try:
        return subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], cwd=REPO, capture_output=True, text=True).stdout.strip()
    except OSError:
        return 'unknown'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--collect', action='store_true', help='run the consultation graph for each sample')
    mode.add_argument('--score', type=Path, metavar='DIR', help='score DIR/collected.jsonl')
    mode.add_argument('--compare', type=Path, nargs='+', metavar='DIR', help='compare scored runs by retrieval mode')
    mode.add_argument('--summarize', type=Path, metavar='DIR',
                      help='rebuild DIR summaries from scores_runs.json without new judge calls')
    parser.add_argument('--only', nargs='*', help='sample IDs, e.g. RAGAS-001 RAGAS-016')
    parser.add_argument('--retrieval', choices=RETRIEVAL_MODES, default='hybrid',
                        help='search method while collecting (evaluation-only patches; hybrid = production)')
    parser.add_argument('--top-k', type=int, default=DEFAULT_TOP_K,
                        help=f'ranked hits sent to the LLM review (production {DEFAULT_TOP_K})')
    parser.add_argument('--rerank', choices=('on', 'off'), default='on',
                        help='off: skip the LLM review and keep the search order (evaluation only)')
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--concurrency', type=int, default=8, help='parallel judge calls while scoring')
    parser.add_argument('--repeat', type=int, default=1, help='score the same collection N times and average')
    parser.add_argument('--price-input', type=float, help='USD per 1M input tokens of the answer model')
    parser.add_argument('--price-output', type=float, help='USD per 1M output tokens of the answer model')
    parser.add_argument('--price-embedding', type=float, default=0.02, help='USD per 1M embedding tokens')
    parser.add_argument('--out', type=Path, default=OUT)
    args = parser.parse_args(argv)
    prices = ({'input': args.price_input, 'output': args.price_output, 'embedding': args.price_embedding}
              if args.price_input is not None and args.price_output is not None else None)

    if args.compare:
        summaries = [json.loads((d / 'summary.json').read_text(encoding='utf-8')) for d in args.compare]
        out_dir = args.out / ('compare_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
        out_dir.mkdir(parents=True, exist_ok=True)
        table = compare_summaries(summaries)
        (out_dir / 'compare.json').write_text(json.dumps({'runs': [s['meta'] for s in summaries], 'table': table},
                                                         ensure_ascii=False, indent=2), encoding='utf-8')
        (out_dir / 'compare.md').write_text(render_comparison(table, summaries), encoding='utf-8')
        print((out_dir / 'compare.md').read_text(encoding='utf-8'))
        return 0

    from dotenv import load_dotenv
    load_dotenv(BACKEND / '.env', override=False)
    samples = load_dataset()
    if args.only:
        samples = [s for s in samples if s['sample_id'] in set(args.only)]

    if args.collect:
        as_of = date.fromisoformat(samples[0]['evaluation_as_of'])
        run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        out_dir = args.out / run_id
        rerank = args.rerank == 'on'
        collect(samples, out_dir, args.workers, as_of, args.retrieval, args.top_k, rerank)
        (out_dir / 'collect_meta.json').write_text(json.dumps({'run_id': run_id, 'commit': _commit(), 'as_of': as_of.isoformat(),
                                                               'retrieval': args.retrieval, 'top_k': args.top_k,
                                                               'rerank': rerank,
                                                               'samples': [s['sample_id'] for s in samples]}, indent=2),
                                                   encoding='utf-8')
        print(f'collected -> {out_dir}')
        return 0

    if args.summarize:
        out_dir = args.summarize
        runs = json.loads((out_dir / 'scores_runs.json').read_text(encoding='utf-8'))
        attach_collection(runs, load_dataset(out_dir / 'collected.jsonl'))
        meta = json.loads((out_dir / 'summary.json').read_text(encoding='utf-8'))['meta']
        meta.setdefault('retrieval', 'hybrid')
        finish(runs, out_dir, meta, prices)
        return 0

    import ragas
    out_dir = args.score
    collected = load_dataset(out_dir / 'collected.jsonl')
    wanted = {s['sample_id'] for s in samples}
    collected = [r for r in collected if r['sample_id'] in wanted]
    meta = {**json.loads((out_dir / 'collect_meta.json').read_text(encoding='utf-8')),
            'judge_model': os.environ['OPENAI_MODEL'], 'judge_max_tokens': JUDGE_MAX_TOKENS, 'embedding_model': EMBEDDING_MODEL,
            'ragas_version': ragas.__version__, 'scored_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    meta['score_repeats'] = args.repeat
    runs = []
    for i in range(args.repeat):
        runs.append(asyncio.run(score_rows(samples, collected, meta['judge_model'], args.concurrency)))
        print(f'[score] run {i + 1}/{args.repeat} done', flush=True)
    (out_dir / 'scores_runs.json').write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding='utf-8')
    finish(runs, out_dir, meta, prices)
    return 0


def finish(runs, out_dir, meta, prices):
    rows = merge_runs(runs)
    summary = aggregate(rows, prices)
    # Run-to-run spread of the headline means shows how much a single run can be trusted.
    per_run = [aggregate(r, prices)['overall'] for r in runs]
    summary['per_run_overall'] = {m: [o[m][0] for o in per_run] for m in METRICS}
    write_scores(rows, summary, out_dir, meta)
    print((out_dir / 'summary.md').read_text(encoding='utf-8'))


def attach_collection(runs, collected):
    """Copy latency/usage from collected rows into saved score rows (runs scored before they were kept)."""
    by_id = {r['sample_id']: r for r in collected}
    for rows in runs:
        for r in rows:
            c = by_id.get(r['sample_id'], {})
            for key in ('elapsed_seconds', 'llm_calls', 'usage', 'reviews', 'review_cut'):
                r.setdefault(key, c.get(key))
    return runs


if __name__ == '__main__':
    sys.exit(main())
