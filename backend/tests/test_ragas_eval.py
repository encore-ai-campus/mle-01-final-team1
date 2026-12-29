"""Offline checks for the RAGAS runner: context rendering, ID hits and aggregation rules."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/run_ragas_eval.py'
spec = importlib.util.spec_from_file_location('run_ragas_eval', SCRIPT)
ragas_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ragas_eval)


class FakeCatalog:
    products = {'fss:saving:1:A': ('savings', {})}
    rates = {'fss:saving:1:A:202610:S:12:S'}
    policies = {'P-9'}

    def product_context(self, pid, rates):
        return f'product {pid} {rates}'

    def policy_context(self, pid):
        return f'policy {pid}'


def _record(agent, data):
    return {'agent': agent, 'output': {'data': data}}


def test_candidate_refs_strip_domain_prefix_and_keep_first_occurrence():
    records = [
        _record('product', {'candidates': [
            {'candidate_id': 'product:fss:saving:1:A', 'selected_rate_option_id': 'fss:saving:1:A:202610:S:12:S'},
            {'candidate_id': 'product:fss:saving:3:C', 'selected_rate_option_id': 'sel',
             'key_attributes': {'rate_options': [{'rate_option_id': 'o1'}, {'rate_option_id': 'o2'}, {'base_rate': 3}]}},
            {'ref': {'candidate_id': 'product:fss:saving:2:B'}, 'name': '두번째', 'institution_name': '은행'},
        ]}),
        _record('fund', {'candidates': [{'candidate_id': 'product:ignored'}]}),
        _record('product', {'candidates': [{'product_id': 'fss:saving:1:A'}]}),
        _record('policy', {'candidates': [{'policy_id': 'P-9'}]}),
    ]
    refs = ragas_eval.candidate_refs(records)
    assert [r['id'] for r in refs] == ['fss:saving:1:A', 'fss:saving:3:C', 'fss:saving:2:B', 'P-9']
    assert refs[0]['rate_option_ids'] == ['fss:saving:1:A:202610:S:12:S']  # no option list: selected one
    assert refs[1]['rate_option_ids'] == ['o1', 'o2']                     # option list wins
    assert refs[2]['rate_option_ids'] == []


def test_fact_mode_counts_only_verified_targets():
    records = [_record('policy', {'mode': 'facts', 'facts': [
        {'status': 'verified', 'entity_ref': {'id': 'policy:P-9'}},
        {'status': 'unverified', 'entity_ref': {'id': 'policy:P-10'}},
    ]})]
    assert [r['id'] for r in ragas_eval.candidate_refs(records)] == ['P-9']


def test_fact_mode_keeps_rate_options_and_names_per_target():
    target = {'kind': 'product_id', 'id': 'fss:deposit:1:A'}
    records = [_record('product', {'mode': 'facts', 'facts': [
        {'status': 'verified', 'field': 'product_name', 'entity_ref': target, 'value': '정기예금'},
        {'status': 'verified', 'field': 'institution_name', 'entity_ref': target, 'value': '어느은행'},
        {'status': 'verified', 'field': 'rate_options', 'entity_ref': target,
         'value': [{'rate_option_id': 'fss:deposit:1:A:202610:S:12'}, {'base_rate': 3}]},
    ]})]
    [ref] = ragas_eval.candidate_refs(records)
    assert ref == {'domain': 'product', 'id': 'fss:deposit:1:A', 'rate_option_ids': ['fss:deposit:1:A:202610:S:12'],
                   'name': '정기예금', 'institution': '어느은행'}


def test_render_contexts_uses_catalog_text_and_marks_unknown_ids():
    refs = [
        {'domain': 'product', 'id': 'fss:saving:1:A', 'rate_option_ids': ['fss:saving:1:A:202610:S:12:S', 'not-in-catalog']},
        {'domain': 'product', 'id': 'fss:saving:1:A', 'rate_option_ids': ['not-in-catalog']},
        {'domain': 'policy', 'id': 'P-9'},
        {'domain': 'product', 'id': 'fss:loan:7:Z', 'name': '전세론', 'institution': '어느은행'},
    ]
    contexts, unmapped = ragas_eval.render_contexts(refs, FakeCatalog())
    assert contexts[0] == "product fss:saving:1:A ['fss:saving:1:A:202610:S:12:S']"
    assert contexts[1] == 'product fss:saving:1:A []'
    assert contexts[2] == 'policy P-9'
    assert '어느은행 전세론' in contexts[3]
    assert unmapped == ['fss:loan:7:Z']


def test_id_hits_use_acceptable_ids_for_hit_and_reference_ids_for_recall():
    sample = {'acceptable_entity_ids': ['a', 'b', 'c'], 'reference_entity_ids': ['a', 'b']}
    assert ragas_eval.id_hits(['c', 'z'], sample) == {'hit': True, 'reference_id_recall': 0.0}
    assert ragas_eval.id_hits(['a'], sample) == {'hit': True, 'reference_id_recall': 0.5}
    assert ragas_eval.id_hits([], sample) == {'hit': False, 'reference_id_recall': 0.0}


def _row(sid, multi, scores, scored=True, domain='product', path='product_structured', hit=True):
    return {'sample_id': sid, 'multi_valid': multi, 'scores': scores, 'scored': scored, 'domain': domain,
            'retrieval_path': path, 'hit': hit, 'status': 'completed' if scored else 'waiting_for_user', 'error': None}


def test_reference_metrics_exclude_multi_valid_from_headline():
    rows = [
        _row('S1', False, {'faithfulness': 1.0, 'answer_correctness': 0.8}),
        _row('S2', True, {'faithfulness': 0.0, 'answer_correctness': 0.2}),
        _row('S3', False, {}, scored=False),
    ]
    summary = ragas_eval.aggregate(rows)
    assert summary['overall']['faithfulness'] == (0.5, 2)        # all answered samples
    assert summary['overall']['answer_correctness'] == (0.8, 1)  # multi_valid excluded
    assert summary['multi_valid_reference_metrics']['answer_correctness'] == (0.2, 1)
    assert summary['answered'] == 2
    assert [r['sample_id'] for r in summary['not_answered']] == ['S3']


def test_missing_scores_are_not_averaged_as_zero():
    rows = [_row('S1', False, {'faithfulness': None}), _row('S2', False, {'faithfulness': 0.6})]
    assert ragas_eval.aggregate(rows)['overall']['faithfulness'] == (0.6, 1)


@pytest.mark.parametrize('name', list(ragas_eval.METRICS))
def test_metric_inputs_never_mix_reference_into_answer_metrics(name):
    sample = {'user_input': 'q', 'reference': 'REF'}
    row = {'answer': 'A', 'retrieved_contexts': ['c']}
    inputs = ragas_eval.metric_inputs(name, sample, row)
    needs_reference, needs_contexts = ragas_eval.METRICS[name]
    assert ('reference' in inputs) is needs_reference
    assert ('retrieved_contexts' in inputs) is needs_contexts


def test_ceilings_score_the_reference_itself():
    sample = {'user_input': 'q', 'reference': 'REF', 'reference_contexts': ['gold']}
    assert ragas_eval.CEILINGS['answer_relevancy'](sample) == {'user_input': 'q', 'response': 'REF'}
    assert ragas_eval.CEILINGS['context_entity_recall'](sample) == {'reference': 'REF', 'retrieved_contexts': ['gold']}


def test_ceiling_aggregation_follows_its_metric_population():
    rows = [
        {**_row('S1', False, {'answer_relevancy': 0.4, 'context_entity_recall': 0.5}),
         'ceilings': {'answer_relevancy': 0.5, 'context_entity_recall': 0.6}},
        {**_row('S2', True, {'answer_relevancy': 0.2, 'context_entity_recall': 0.1}),
         'ceilings': {'answer_relevancy': 0.3, 'context_entity_recall': 0.9}},
    ]
    summary = ragas_eval.aggregate(rows)
    assert summary['overall']['answer_relevancy_ceiling'] == (0.4, 2)       # all answered
    assert summary['overall']['context_entity_recall_ceiling'] == (0.6, 1)  # multi_valid excluded
    assert summary['multi_valid_ceilings']['context_entity_recall'] == (0.9, 1)


def test_calculation_contexts_name_the_candidate_and_skip_failed_calls():
    records = [
        _record('product', {'candidates': [{'candidate_id': 'product:x', 'name': '적금A', 'institution_name': '은행'}]}),
        {'agent': 'fund', 'output': {'data': {
            'calculation_evidence': {'e1': {'inputs': {'monthly': 100000, 'months': 36, 'nested': {'a': 1}}}},
            'calculations': [
                {'status': 'completed', 'tool': 'calc_savings', 'evidence_ref': 'e1',
                 'provenance': [{'candidate_ref': 'product:x'}], 'data': {'principal': 3600000, 'flag': True}},
                {'status': 'failed', 'tool': 'calc_other', 'evidence_ref': 'e2', 'data': {'principal': 1}},
            ]}}},
    ]
    lines = ragas_eval.calculation_contexts(records, ragas_eval.candidate_names(records))
    assert lines == ['[calculation] calc_savings (은행 적금A) | 입력 monthly=100000, months=36 | 결과 principal=3600000']


def test_faithfulness_is_judged_against_search_and_calculation_contexts():
    row = {'answer': 'A', 'retrieved_contexts': ['search'], 'calculation_contexts': ['calc']}
    sample = {'user_input': 'q', 'reference': 'R'}
    assert ragas_eval.metric_inputs('faithfulness', sample, row)['retrieved_contexts'] == ['search', 'calc']
    assert ragas_eval.metric_inputs('context_recall', sample, row)['retrieved_contexts'] == ['search']


def test_repeated_scoring_averages_per_sample_and_skips_missing_runs():
    def run(cp, note=None):
        return [{**_row('S1', False, {'context_precision': cp}), 'ceilings': {'answer_relevancy': 0.5},
                 'score_notes': {'context_precision': note} if note else {}}]
    merged = ragas_eval.merge_runs([run(0.0), run(1.0), run(None, 'judge error')])
    assert merged[0]['scores']['context_precision'] == 0.5
    assert merged[0]['ceilings']['answer_relevancy'] == 0.5
    assert merged[0]['score_notes']['context_precision'] == 'run3: judge error'


# ---------------------------------------------------------------- search-method comparison

def test_task_success_counts_unanswered_as_failure_and_strict_skips_multi_valid():
    rows = [
        _row('S1', False, {'answer_correctness': 0.7}),
        _row('S2', False, {'answer_correctness': 0.3}),
        _row('S3', False, {}, scored=False),
        _row('S4', False, {'answer_correctness': 0.9}, hit=False),
        _row('S5', True, {'answer_correctness': 0.1}),
    ]
    ts = ragas_eval.task_success(rows)
    assert ts['basic'] == (0.6, 5)          # S1, S2, S5 answered with an acceptable entity
    assert ts['strict'] == (0.25, 4)        # only S1 among single-valid samples


def test_percentile_interpolates_and_ignores_missing():
    assert ragas_eval.percentile([10, None, 20, 30, 40], 0.5) == 25.0
    assert ragas_eval.percentile([10, 20, 30, 40], 0.95) == 38.5
    assert ragas_eval.percentile([None], 0.5) is None


def test_row_cost_prices_input_output_and_embedding_tokens():
    usage = {'tokens_by_role': {'planner': 1000, 'policy_embedding': 500},
             'observed_output_tokens_by_role': {'planner': 200}}
    prices = {'input': 1.0, 'output': 10.0, 'embedding': 0.02}
    assert ragas_eval.row_cost(usage, prices) == pytest.approx((800 * 1 + 200 * 10 + 500 * 0.02) / 1e6)
    assert ragas_eval.row_cost(usage, None) is None


def test_operations_report_latency_tokens_and_cost():
    rows = [{**_row('S1', False, {}), 'elapsed_seconds': 10, 'usage': {
                'observed_tokens': 1000, 'total_tokens': 1000, 'tokens_by_role': {'a': 1000},
                'observed_output_tokens_by_role': {'a': 100}}},
            {**_row('S2', False, {}, scored=False), 'elapsed_seconds': 30, 'usage': None}]
    ops = ragas_eval.operations(rows, {'input': 2.0, 'output': 8.0, 'embedding': 0.02})
    assert ops['latency_p50_seconds'] == 20.0
    assert ops['tokens_mean'] == 1000 and ops['output_tokens_mean'] == 100
    assert ops['cost_usd_mean'] == pytest.approx((900 * 2 + 100 * 8) / 1e6, abs=1e-4)
    assert ops['usage_samples'] == 1


def _product(pid, kind, *options):
    return {'source_id': pid, 'name': pid, 'category': kind,
            'key_attributes': {'institution_name': '은행', 'rate_options': [
                {'rate_option_id': rid, 'disclosure_id': 'd-' + pid, 'base_rate': {'value': rate}} for rid, rate in options]}}


def test_vector_ranking_uses_similarity_not_rate_and_keeps_best_option():
    hits = [_product('high-rate', 'savings', ('h1', 9.0)),
            _product('similar', 'savings', ('s1', 2.0), ('s2', 1.0)),
            _product('loan', 'loan', ('l1', 3.0))]
    vectors = {'h1': [0.0, 1.0], 's1': [0.6, 0.8], 's2': [1.0, 0.0], 'l1': [1.0, 0.0]}
    ordered, unknown, excluded = ragas_eval.rank_products_by_vector(
        hits, {'product_types': ['savings']}, [1.0, 0.0], lambda h, o: vectors[o['rate_option_id']])
    assert [h['source_id'] for h in ordered] == ['similar', 'high-rate']
    assert ordered[0]['selected_rate_option_id'] == 's2'
    assert ordered[0]['key_attributes']['rate_options'] == [hits[1]['key_attributes']['rate_options'][1]]
    assert ordered[0]['disclosure_id'] == 'd-similar'
    assert hits[1]['key_attributes']['rate_options'][0]['rate_option_id'] == 's1'  # input not mutated
    assert (unknown, excluded) == (0, 0)


def test_product_chunk_falls_back_to_hit_fields_for_unknown_catalog_ids():
    class Empty:
        def product_context(self, pid, rates):
            raise KeyError(pid)
    hit = _product('P1', 'deposit', ('r1', 3.1))
    hit['key_attributes']['rate_options'][0]['term_months'] = {'value': 12}
    text = ragas_eval.product_chunk(hit, hit['key_attributes']['rate_options'][0], Empty())
    assert text == '[deposit] 은행 P1 | 12개월 기본 3.1%'
    assert ragas_eval.product_chunk(hit, {'rate_option_id': 'r1'}, FakeCatalog()) == "product P1 ['r1']"


def test_embedding_cache_persists_chunks_only_and_embeds_missing_once(tmp_path):
    calls = []

    def embed(texts):
        calls.append(list(texts))
        return [[float(len(t)), 1.0] for t in texts]
    path = tmp_path / 'vectors.json'
    cache = ragas_eval.EmbeddingCache(path, embed)
    assert cache.chunks(['ab', 'abc', 'ab']) == [[2.0, 1.0], [3.0, 1.0], [2.0, 1.0]]
    cache.query('질문')
    cache.query('질문')
    assert calls == [['ab', 'abc'], ['질문']]
    reloaded = ragas_eval.EmbeddingCache(path, embed)
    assert reloaded.chunks(['abc']) == [[3.0, 1.0]] and len(calls) == 2
    assert len(reloaded.vectors) == 2  # the query vector was not written


def test_vector_filter_and_order_passes_policies_and_queryless_calls_through(tmp_path):
    seen = []

    def original(hits, spec, domain, **kwargs):
        seen.append(domain)
        return 'original'
    cache = ragas_eval.EmbeddingCache(tmp_path / 'v.json', lambda texts: [[1.0, 0.0] for _ in texts])
    run = ragas_eval.vector_filter_and_order(original, cache)
    assert run([], {}, 'policy') == 'original'
    assert run([], {}, 'product', monthly_contribution=1) == 'original'  # no query set
    token = ragas_eval._PRODUCT_QUERY.set('적금 추천')
    try:
        ordered, _, _ = run([_product('P1', 'savings', ('r1', 1.0))], {'product_types': ['savings']}, 'product')
    finally:
        ragas_eval._PRODUCT_QUERY.reset(token)
    assert seen == ['policy', 'product'] and [h['source_id'] for h in ordered] == ['P1']


class LexicalRecorder:
    def __init__(self):
        self.calls = []

    def _policy_lexical(self, request, route):
        self.calls.append((request['search_spec'], route))
        return ['hit'], False, False, []


def test_graph_policies_use_keyword_route_and_derive_words_without_keywords():
    searcher = LexicalRecorder()
    spec = {'semantic_query': '청년 월세 지원 정책', 'retrieval': {'strategy': 'semantic', 'target_regions': []}}
    ragas_eval.graph_policies(searcher, {'search_spec': spec, 'objective': '정책 추천'})
    sent, route = searcher.calls[-1]
    assert route == 'keyword' and sent['retrieval']['strategy'] == 'keyword'
    assert sent['retrieval']['keywords']['preferred']
    assert spec['retrieval'] == {'strategy': 'semantic', 'target_regions': []}  # request not mutated

    keyed = {'semantic_query': 'x', 'retrieval': {'strategy': 'keyword', 'keywords': {'required': ['취업']}}}
    ragas_eval.graph_policies(searcher, {'search_spec': keyed, 'objective': ''})
    assert searcher.calls[-1] == (keyed, 'keyword')


def test_vector_policies_call_the_base_ann_path_with_a_query(monkeypatch):
    import agent.node_agents.search.neo4j_searcher as base
    sent = []
    monkeypatch.setattr(base.Neo4jSearcher, '_policies', lambda self, request: sent.append(request) or ([], False, False, []))
    ragas_eval.vector_policies(object(), {'search_spec': {'semantic_query': None}, 'objective': '청년 주거 지원'})
    assert sent[0]['search_spec']['semantic_query'] == '청년 주거 지원'


def test_retrieval_mode_patches_only_inside_the_block():
    import agent.node_agents.search.neo4j_searcher as base
    from agent.node_agents.search.retrieval import Phase2Neo4jSearcher
    policies, products, order = Phase2Neo4jSearcher._policies, Phase2Neo4jSearcher._products, base.filter_and_order
    with ragas_eval.retrieval_mode('hybrid'):
        assert Phase2Neo4jSearcher._policies is policies and base.filter_and_order is order
    with ragas_eval.retrieval_mode('graph'):
        assert Phase2Neo4jSearcher._policies is ragas_eval.graph_policies
        assert Phase2Neo4jSearcher._products is products
    with ragas_eval.retrieval_mode('vector', cache=object()):
        assert Phase2Neo4jSearcher._policies is ragas_eval.vector_policies
        assert Phase2Neo4jSearcher._products is ragas_eval.vector_products
        assert base.filter_and_order is not order
    assert (Phase2Neo4jSearcher._policies, Phase2Neo4jSearcher._products, base.filter_and_order) == (policies, products, order)
    with pytest.raises(ValueError):
        with ragas_eval.retrieval_mode('bm25'):
            pass


def _summary(mode, domain, faith, basic):
    return {'meta': {'run_id': mode + domain, **({'retrieval': mode} if mode != 'hybrid' else {})}, 'samples': 1,
            'by_domain': {domain: {'faithfulness': (faith, 1)}},
            'task_success_by_domain': {domain: {'basic': (basic, 1)}}, 'operations_by_domain': {domain: {}}}


def test_compare_groups_runs_by_mode_and_domain():
    table = ragas_eval.compare_summaries([
        _summary('hybrid', 'policy', 0.6, 1.0), _summary('hybrid', 'policy', 0.4, 0.0),
        _summary('graph', 'policy', 0.3, 0.5), _summary('vector', 'product', 0.2, 0.0)])
    assert table['policy']['hybrid/K10']['faithfulness'] == (0.5, 2)
    assert table['policy']['hybrid/K10']['task_success_basic'] == (0.5, 2)
    assert list(table['policy']) == ['hybrid/K10', 'graph/K10'] and set(table['product']) == {'vector/K10'}
    assert table['policy']['graph/K10']['latency_p50_seconds'] == (None, 0)


def test_attach_collection_fills_latency_and_usage_into_saved_scores():
    runs = [[{'sample_id': 'S1'}, {'sample_id': 'S2', 'elapsed_seconds': 5}]]
    collected = [{'sample_id': 'S1', 'elapsed_seconds': 12.5, 'llm_calls': 4, 'usage': {'observed_tokens': 9}},
                 {'sample_id': 'S2', 'elapsed_seconds': 99}]
    ragas_eval.attach_collection(runs, collected)
    assert runs[0][0]['elapsed_seconds'] == 12.5 and runs[0][0]['usage'] == {'observed_tokens': 9}
    assert runs[0][1]['elapsed_seconds'] == 5


# ---------------------------------------------------------------- Top-K and reranking

def test_compare_separates_top_k_and_rerank_settings():
    runs = [_summary('hybrid', 'policy', 0.5, 1.0), _summary('hybrid', 'policy', 0.3, 0.0)]
    runs[1]['meta'].update(top_k=20)
    runs.append(_summary('hybrid', 'policy', 0.1, 0.0))
    runs[2]['meta'].update(top_k=10, rerank=False)
    runs.append(_summary('hybrid', 'policy', 0.2, 0.0))
    runs[3]['meta'].update(top_k=5)
    table = ragas_eval.compare_summaries(runs)
    assert list(table['policy']) == ['hybrid/K5', 'hybrid/K10', 'hybrid/K10/no-rerank', 'hybrid/K20']
    assert table['policy']['hybrid/K10']['faithfulness'] == (0.5, 1)  # older run = production settings


def test_review_pool_sets_max_pool_only_inside_the_block():
    from agent.node_agents.search import engine
    before = engine.MAX_POOL
    with ragas_eval.review_pool(20):
        assert engine.MAX_POOL == 20
    assert engine.MAX_POOL == before
    with pytest.raises(ValueError):
        with ragas_eval.review_pool(0):
            pass


def _hit(sid, status='eligible'):
    return {'source_id': sid, 'eligibility': {'status': status}}


def test_passthrough_keeps_search_order_skips_ineligible_and_respects_limit():
    context = {'candidate_limit': 2, 'hits': [_hit('A'), _hit('B', 'ineligible'), _hit('C', 'needs_check'), _hit('D')]}
    decision = ragas_eval.passthrough_decision(context)
    assert decision['mode'] == 'recommendations' and decision['needed_fields'] == []
    assert [x['source_id'] for x in decision['selected']] == ['A', 'C']
    assert all(x['reason'] and x['review_checks'] == [] for x in decision['selected'])
    empty = ragas_eval.passthrough_decision({'candidate_limit': 3, 'hits': [_hit('B', 'ineligible')]})
    assert empty == {'mode': 'no_match', 'selected': [], 'needed_fields': []}


def test_passthrough_decision_passes_the_engine_contract():
    from agent.node_agents.search.engine import _validate_decision
    hits = {sid: {**_hit(sid), 'evidence_refs': []} for sid in ('A', 'C')}
    decision = ragas_eval.passthrough_decision({'candidate_limit': 3, 'hits': list(hits.values())})
    mode, selected, needed, dropped = _validate_decision(decision, hits, 3, 'policy', {})
    assert mode == 'recommendations' and [x['source_id'] for x in selected] == ['A', 'C'] and dropped == 0


def test_review_wrapper_logs_every_review_and_skips_llm_when_rerank_off():
    calls, log = [], []

    def selector(context):
        calls.append(context)
        return 'llm decision'
    context = {'domain': 'product', 'candidate_limit': 1, 'hits': [_hit('A'), _hit('B')]}
    assert ragas_eval.review_wrapper(selector, log, rerank=True)(context) == 'llm decision'
    off = ragas_eval.review_wrapper(selector, log, rerank=False)(context)
    assert len(calls) == 1 and [x['source_id'] for x in off['selected']] == ['A']
    assert log == [{'domain': 'product', 'reviewed': 2, 'candidate_limit': 1}] * 2


def test_review_cut_and_review_statistics():
    records = [{'output': {'warnings': ['X']}}, {'output': {'warnings': ['REVIEW_POOL_TRIMMED_FOR_SIZE']}}]
    assert ragas_eval.review_cut(records) and not ragas_eval.review_cut([{'output': None}])
    rows = [{**_row('S1', False, {}), 'reviews': [{'reviewed': 10}, {'reviewed': 6}], 'review_cut': True},
            {**_row('S2', False, {}), 'reviews': [], 'review_cut': False}]
    ops = ragas_eval.operations(rows)
    assert ops['reviewed_hits_mean'] == 8 and ops['review_cut_samples'] == 1
