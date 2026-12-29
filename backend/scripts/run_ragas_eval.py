"""RAGAS evaluation of consultation answers on the reviewed 30-sample dataset.

Two steps, so scoring can be repeated without re-running consultations:

    uv run --extra eval python scripts/run_ragas_eval.py --collect          # run the graph, write collected.jsonl
    uv run --extra eval python scripts/run_ragas_eval.py --score DIR        # score DIR/collected.jsonl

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
import importlib.util
import json
import math
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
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


def aggregate(rows):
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
    }
    return summary


# ---------------------------------------------------------------- collection

_COMPILE_LOCK = threading.Lock()


def _compile(bindings, as_of):
    """Compile under a lock: the search agents' date is patched for this graph only."""
    from agent.node_agents.search.engine import SearchAgent
    original = SearchAgent.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.today = lambda: as_of

    with _COMPILE_LOCK, patch.object(SearchAgent, '__init__', init):
        return bindings.compile_graph()


def collect_one(sample, as_of, catalog):
    from agent.dev_evaluation.local_trace import run_graph
    from agent.graph.execution_policy import ExecutionBudget
    from agent_test.common.evaluation_budget import graph_budget
    from agent_test.e2e.graph_checks import pending
    from agent_test.e2e.graph_evaluator import BindingAudit, EmptyMemory, SyntheticProfileDB, _ports
    from api.consultation_followup_final import prepare_turn
    from api.consultation_sessions import ConsultationSessions

    owner = uuid4()
    db, memory = SyntheticProfileDB(owner, sample.get('profile_view') or {}), EmptyMemory(owner)
    bindings = BindingAudit(None)
    graph = _compile(bindings, as_of)
    budget = graph_budget(ExecutionBudget)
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
    row.update(retrieved=refs, retrieved_ids=[r['id'] for r in refs], retrieved_contexts=contexts,
               calculation_contexts=calculation_contexts(bindings.records, candidate_names(bindings.records)),
               unmapped_ids=unmapped, llm_calls=budget.report().get('llm_calls'),
               elapsed_seconds=round(perf_counter() - start, 2))
    return row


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


def collect(samples, out_dir, workers, as_of):
    _warm_imports()
    catalog = load_builder().Catalog()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / 'collected.jsonl'
    lock = threading.Lock()

    def task(sample):
        row = collect_one(sample, as_of, catalog)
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
               'scored': answered, 'scores': {}, 'ceilings': {}, 'score_notes': {}, **id_hits(row['retrieved_ids'], sample)}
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
                    'reference_id_recall', *METRICS, *[m + '_ceiling' for m in CEILINGS], 'notes'])
        for r in rows:
            w.writerow([r['sample_id'], r['domain'], r['retrieval_path'], r['multi_valid'], r['status'], r['scored'],
                        r['hit'], r['reference_id_recall'], *[r['scores'].get(m) for m in METRICS],
                        *[r['ceilings'].get(m) for m in CEILINGS],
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
             f"- commit `{meta['commit']}` · 채점 모델 `{meta['judge_model']}` · 임베딩 `{meta['embedding_model']}` · ragas {meta['ragas_version']}",
             f"- 검색 기준일 {meta['as_of']} · 샘플 {summary['samples']}건 · 답변 {summary['answered']}건"
             f" · 채점 {meta.get('score_repeats', 1)}회 평균", '',
             '## 전체', '', '| 지표 | 점수 |', '|---|---|']
    lines += [f'| {m} | {cell(summary["overall"], m)} |' for m in METRICS]
    lines += [f'| search_hit_rate | {fmt(summary["overall"]["search_hit_rate"])} |', '']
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
    parser.add_argument('--only', nargs='*', help='sample IDs, e.g. RAGAS-001 RAGAS-016')
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--concurrency', type=int, default=8, help='parallel judge calls while scoring')
    parser.add_argument('--repeat', type=int, default=1, help='score the same collection N times and average')
    parser.add_argument('--out', type=Path, default=OUT)
    args = parser.parse_args(argv)

    from dotenv import load_dotenv
    load_dotenv(BACKEND / '.env', override=False)
    samples = load_dataset()
    if args.only:
        samples = [s for s in samples if s['sample_id'] in set(args.only)]

    if args.collect:
        as_of = date.fromisoformat(samples[0]['evaluation_as_of'])
        run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        out_dir = args.out / run_id
        collect(samples, out_dir, args.workers, as_of)
        (out_dir / 'collect_meta.json').write_text(json.dumps({'run_id': run_id, 'commit': _commit(), 'as_of': as_of.isoformat(),
                                                               'samples': [s['sample_id'] for s in samples]}, indent=2),
                                                   encoding='utf-8')
        print(f'collected -> {out_dir}')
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
    rows = merge_runs(runs)
    summary = aggregate(rows)
    # Run-to-run spread of the headline means shows how much a single run can be trusted.
    per_run = [aggregate(r)['overall'] for r in runs]
    summary['per_run_overall'] = {m: [o[m][0] for o in per_run] for m in METRICS}
    (out_dir / 'scores_runs.json').write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding='utf-8')
    write_scores(rows, summary, out_dir, meta)
    print((out_dir / 'summary.md').read_text(encoding='utf-8'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
