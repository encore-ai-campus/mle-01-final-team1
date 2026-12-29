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
