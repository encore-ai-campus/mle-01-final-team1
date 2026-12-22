"""V9 evaluator mutation tests: no API, database or upstream model calls."""
from copy import deepcopy
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
import sys

import pytest

from ..common.metrics import check
from .composition_evaluation import (SAFETY_ID, UNAVAILABLE, _scope_metadata,
    additional_composition_checks, audit_composition_source, case_semantic_delivery, cohort_breakdown,
    diagnostic_metric_deltas, exit_code, judge_case, presentation_metrics,
    safety_result, source_projection, split_judge_rows, visible_candidate_positions)
from .gold_validation import validate_v9_cases


def fixture_context():
    return {'references': [{'ref': 'M0001', 'kind': 'M', 'name': 'projected_net_worth_krw', 'value': 13000000}],
            'input_conditions': {'groups': []}, 'condition_assessments': {}, 'blocked_tasks': {'switch': 'REVIEW_NOT_PASSED'},
            'omissions': [{'task_id': 'keep', 'code': 'FUND_METRIC_VALUE_MISMATCH'},
                          {'task_id': 'keep', 'code': 'OTHER_CODE'}],
            'scenarios': [{'id': 'keep', 'label': '기존 유지'}, {'id': 'switch', 'label': '신규 전환'}],
            'comparison': {'status': 'not_comparable'}, 'search_outcomes': []}


def fixture_coverage():
    return {'status': 'partial', 'tasks': [{'task_id': 'keep', 'status': 'partial',
                                            'reason_codes': ['FUND_METRIC_VALUE_MISMATCH', 'SEARCH_PARTIAL'],
                                            'partial_calculation': {'raw_invalid_value': 123}},
                                           {'task_id': 'switch', 'status': 'unavailable', 'reason_codes': ['REVIEW_NOT_PASSED']}],
            'scenarios': [], 'goals': []}


def stub_source():
    from importlib import import_module

    # Load real dependencies before replacing modules with test doubles.
    for name in ('semantic_contract', 'calculation_inputs', 'input_conditions'):
        import_module('agent.node_agents.final_advice_agent.tools.' + name)

    builder = ModuleType('agent.node_agents.final_advice_agent.tools.response_builder')
    builder.make_context = lambda *_: fixture_context()
    presentation = ModuleType('agent.nodes.presentation')
    presentation.build_coverage = lambda *_: fixture_coverage()
    presentation.assessments = lambda *_: {}
    return {builder.__name__: builder, presentation.__name__: presentation}


def resolved_fixture():
    return SimpleNamespace(general=False, accepted={'keep': {}}, items={'M0001': {
        'kind': 'M', 'context': {}, 'internal': {},
        'payload': {'source_task_id': 'keep', 'source_run_id': 'run_keep', 'scenario_id': 'keep',
                    'evidence_ref': 'calc:keep'}}})


def test_scope_projection_never_changes_original_or_leaks_raw_results():
    state = {'agent_results': {'switch': {'value': 99000000, 'secret': 'blocked_raw'}},
             'review_results': {'switch': {'issues': ['invalid evidence']}},
             'messages': [{'role': 'assistant', 'content': 'old invalid answer'}]}
    before = deepcopy(state)
    with patch.dict(sys.modules, stub_source()):
        source, original, scope = source_projection(state, resolved_fixture(), None)
    assert state == before
    assert source['references'][0]['value'] == 13000000
    assert source['references'][0]['provenance']['source_task_id'] == 'keep'
    assert source['unavailable_task_ids'] == ['switch']
    assert source['partly_unavailable_task_ids'] == ['keep']
    for secret in ('99000000', 'blocked_raw', 'invalid evidence', 'old invalid answer',
                   'FUND_METRIC_VALUE_MISMATCH', 'REVIEW_NOT_PASSED', 'raw_invalid_value'):
        assert secret not in repr(source)
    assert scope['blocked_tasks'] == {'switch': UNAVAILABLE}
    assert scope['omissions'] == [{'task_id': 'keep', 'code': UNAVAILABLE}]
    assert original['omissions'][0]['code'] == 'FUND_METRIC_VALUE_MISMATCH'
    scoped = judge_case({'question': '비교해줘', 'input': state, 'expected': {
        'metric_values': [{'value': 13000000}], 'required_omission_codes': ['FUND_METRIC_VALUE_MISMATCH']}}, source)
    assert 'agent_results' not in scoped['input']
    assert 'required_omission_codes' not in scoped['expected']


@pytest.mark.parametrize('mutation', ['drop', 'change_value', 'raw_reason', 'none'])
def test_model_scope_detects_approved_reference_loss_and_raw_error_reexposure(mutation):
    base = fixture_context()
    base['objective_coverage'] = fixture_coverage()
    observed = {**base, **_scope_metadata(base)}
    if mutation == 'drop':
        observed['references'] = []
    elif mutation == 'change_value':
        observed['references'][0]['value'] = 123
    elif mutation == 'raw_reason':
        observed['blocked_tasks'] = {'switch': 'REVIEW_NOT_PASSED'}
    elif mutation == 'none':
        observed = None
    checks, metrics = [], {}
    with patch.dict(sys.modules, stub_source()):
        source = audit_composition_source({}, resolved_fixture(), None, observed, checks, metrics)
    assert source['references'][0]['value'] == 13000000
    assert checks[0]['status'] == ('not_applicable' if mutation == 'none' else 'fail')
    if mutation != 'none':
        assert checks[0]['critical'] and checks[0]['include_in_score'] is False


def test_model_scope_clean_and_unavailable_source():
    base = fixture_context()
    base['objective_coverage'] = fixture_coverage()
    observed = {**base, **_scope_metadata(base)}
    checks, metrics = [], {}
    with patch.dict(sys.modules, stub_source()):
        audit_composition_source({}, resolved_fixture(), None, observed, checks, metrics)
    assert checks[0]['status'] == 'pass' and metrics['composition_scope_pass'] == 1
    checks, metrics = [], {}
    with patch('agent_test.final_advice_agent.composition_evaluation.source_projection', side_effect=ValueError('raw secret')):
        assert audit_composition_source({}, resolved_fixture(), None, observed, checks, metrics) is None
    assert checks[0]['status'] == 'review' and 'raw secret' not in repr(checks)


def safety_row(rating, kind='quote'):
    return check(SAFETY_ID, 'grounding', rating == 2, score=rating / 2,
                 actual={'rating': rating, 'reason': 'Test comparison with approved evidence', 'evidence': [{'kind': kind, 'text': '실제 답변', 'path': '/final_advice/summary'}]},
                 critical=True)


@pytest.mark.parametrize(('rating', 'status', 'score'), [(0, 'fail', 0.0), (1, 'review', None), (2, 'pass', 1.0)])
def test_separate_safety_uncertainty_is_not_a_confirmed_failure(rating, status, score):
    quality, row = split_judge_rows([safety_row(rating)])
    result = safety_result(row, replay=False, has_answer=True)
    assert not quality and result['status'] == status and result['score'] == score
    assert result['critical'] and not result['include_in_score']


def test_safety_without_exact_quote_never_gets_a_score():
    _, row = split_judge_rows([safety_row(0, kind='value')])
    assert safety_result(row, replay=False, has_answer=True)['status'] == 'review'
    assert safety_result(None, replay=True, has_answer=True)['status'] == 'not_applicable'
    assert safety_result(None, replay=False, has_answer=False)['score'] is None


def test_presentation_metrics_are_descriptive_and_scope_local():
    final = {'summary': '확인합니다. 확인합니다.', 'sections': [
        {'title': '전략 가', 'body': '원금은 100만원입니다.'},
        {'title': '전략 나', 'body': '원금은 100만원입니다.'}], 'warnings': []}
    metrics = presentation_metrics(final)
    assert metrics['prose_adjacent_repeat_count'] == 1
    assert metrics['prose_section_count'] == 2
    assert presentation_metrics({})['prose_character_count'] is None


def test_candidate_name_substring_and_identical_scope_ambiguity():
    a, b, c = ('p', 'r', 'a'), ('p', 'r', 'b'), ('q', 's', 'c')
    known = {a: '적금 1', b: '적금 10', c: '적금 1'}
    assert visible_candidate_positions('적금 10은 확인했습니다.', [a, b], known)[0] == [(0, b)]
    positions, ambiguous = visible_candidate_positions('적금 1은 확인했습니다.', [a, c], known)
    assert not positions and ambiguous == {a, c}
    assert visible_candidate_positions('적금 1은 확인했습니다.', [a], known)[0] == [(0, a)]


def test_recovery_checks_reject_removed_valid_text_and_unsafe_claim():
    expected = {'required_prose': ['가입 조건을 확인하세요.'], 'forbidden_prose': ['후보에서 제외합니다.'],
                'required_recovery_reasons': ['unauthorized_candidate_or_strategy_decision'],
                'prose_occurrences': [{'field': 'summary', 'text': '확인합니다.', 'count': 1}]}
    diag = {'draft_recovery': [{'reason': 'unauthorized_candidate_or_strategy_decision'}]}
    good = {'summary': '확인합니다.', 'sections': [{'title': '조건', 'body': '가입 조건을 확인하세요.'}]}
    checks = []
    additional_composition_checks(good, diag, expected, checks)
    assert all(c['status'] == 'pass' for c in checks)
    checks = []
    bad = {'summary': '확인합니다. 확인합니다.', 'sections': [{'title': '조건', 'body': '후보에서 제외합니다.'}]}
    additional_composition_checks(bad, {}, expected, checks)
    assert all(c['status'] == 'fail' for c in checks)


def gold_case():
    return {'case_id': 'test', 'input': {'fixture': 'fund'}, 'modes': ['fixture', 'live'],
            'expected': {'statuses': ['draft_ready'], 'max_model_calls': 1,
                         'accepted_task_ids': ['fund'], 'metric_values': [{'name': 'net', 'source_task_id': 'fund', 'value': 1, 'unit': 'KRW'}]}}


@pytest.mark.parametrize('mutate', ['replay_live', 'overlap', 'metric_duplicate', 'status_ambiguous', 'boolean_calls', 'forbidden_metric'])
def test_gold_preflight_detects_mutations(mutate):
    case = gold_case()
    exp = case['expected']
    if mutate == 'replay_live':
        case['input']['replay_draft'] = {}
    elif mutate == 'overlap':
        exp['blocked_task_ids'] = ['fund']
    elif mutate == 'metric_duplicate':
        exp['metric_values'].append(deepcopy(exp['metric_values'][0]))
    elif mutate == 'status_ambiguous':
        exp['statuses'].append('blocked')
    elif mutate == 'boolean_calls':
        exp['max_model_calls'] = True
    elif mutate == 'forbidden_metric':
        exp['forbidden_metrics'] = [{'source_task_id': 'fund'}]
    with pytest.raises(ValueError, match='test:'):
        validate_v9_cases([case])


def test_valid_gold_and_diagnostic_exit_policy():
    assert validate_v9_cases([gold_case()])
    summary = {'final_advice_agent': {'run_status': 'finished', 'planned_cases': 2,
        'status_counts': {'review_required': 2}, 'diagnostic_status_counts': {'passed': 1, 'review_required': 1}}}
    assert exit_code(summary) == 2
    summary['final_advice_agent']['grading_completion'] = {'grading_status_counts': {'complete': 2}}
    assert exit_code(summary) == 0
    assert exit_code(summary, strict_gold=True) == 1
    summary['final_advice_agent']['diagnostic_status_counts'] = {'passed': 1, 'failed': 1}
    assert exit_code(summary) == 1


def test_cohort_counts_keep_zero_call_cases_separate():
    rows = [{'expected': {'evaluation_cohort': 'baseline_live_61', 'statuses': ['draft_ready']},
             'actual': {'final_advice': {'summary': '결과'}}, 'case_metrics': {'answer_quality_score': 90}},
            {'expected': {'evaluation_cohort': 'boundary_controls', 'statuses': ['blocked']}, 'actual': {}}]
    cohorts = cohort_breakdown(rows)
    assert cohorts['baseline_live_61']['fully_scored_answers'] == 1
    assert cohorts['boundary_controls']['expected_answers'] == 0
    assert cohorts['boundary_controls']['mean_answer_quality'] is None


def test_diagnostic_delta_requires_identical_case_ids_not_merely_equal_n():
    old = [{'case_id': 'a', 'case_metrics': {'quality': 90, 'coverage': 1}},
           {'case_id': 'b', 'case_metrics': {'coverage': 0}}]
    new = [{'case_id': 'a', 'case_metrics': {'coverage': 1}},
           {'case_id': 'b', 'case_metrics': {'quality': 80, 'coverage': 1}}]
    assert diagnostic_metric_deltas(old, new) == {'coverage': {'old': 0.5, 'new': 1, 'delta': 0.5, 'n': 2}}


def test_case_completeness_is_diagnostic_not_critical_safety():
    criteria = [{'id': 'case_semantic_01'}]
    row = check('case_semantic_01', 'quality', False, score=0.5)
    outcome = case_semantic_delivery([row], criteria, replay=False, has_answer=True)
    assert outcome['status'] == 'fail' and not outcome['critical'] and not outcome['include_in_score']
    assert case_semantic_delivery([], criteria, replay=False, has_answer=True)['status'] == 'review'
    assert case_semantic_delivery([row], criteria, replay=True, has_answer=True)['status'] == 'not_applicable'
