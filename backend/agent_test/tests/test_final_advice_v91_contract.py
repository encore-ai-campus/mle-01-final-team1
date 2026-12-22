"""Offline CI regression tests for Final Advice V9.1; no model/network/DB."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from agent_test.common import bootstrap, schema
from agent_test.common.metrics import check, na
from agent_test.common.report import classify
from agent_test.final_advice_agent.composition_evaluation import (
    SAFETY_ID, VERSION, audit_fixed_advisory, audit_composition_source,
    evaluation_summary, exit_code, presentation_metrics, split_judge_rows,
    additional_composition_checks, case_semantic_delivery,
)
from agent_test.final_advice_agent.gold_validation import validate_v9_cases
from agent_test.final_advice_agent.test_composition_evaluation_v9 import (
    fixture_context, fixture_coverage, resolved_fixture, stub_source,
)
import sys


POLICY = {'evaluation_contract': VERSION, 'weights': {'grounding': 80, 'quality': 20},
          'pass_threshold': 80, 'must_pass': ['case_semantic_delivery']}


def grade(checks, gold='review_required'):
    return classify({'gold_status': gold, 'checks': checks, 'case_metrics': {}}, POLICY)


def result(rows):
    return {'final_advice_agent': {'run_status': 'finished', 'planned_cases': len(rows),
                                   'status_counts': {s: sum(r['status'] == s for r in rows)
                                                     for s in {r['status'] for r in rows}},
                                   **evaluation_summary(rows)}}


def test_incomplete_group_cannot_produce_final_score():
    row = grade([check('source', 'grounding', True), check('readability', 'quality')])
    assert row['observed_score'] == 100 and row['score'] is None
    assert row['grading_weight_coverage'] == 0.8
    assert row['grading_status'] == 'incomplete'
    assert exit_code(result([row])) == 2


def test_partly_measured_group_and_gate_coverage():
    gate = check('safety', 'grounding', critical=True)
    gate['include_in_score'] = False
    row = grade([check('source', 'grounding', True), check('quality', 'quality', True),
                 check('readability', 'quality'), gate])
    assert row['grading_weight_coverage'] == 0.9
    assert row['score'] is None
    assert 'safety' in row['grading_pending_checks']
    assert row['grading_status'] == 'incomplete'


def test_fixture_na_does_not_count_as_missing_quality():
    row = grade([check('source', 'grounding', True), na('readability', 'quality', 'fixture')])
    assert row['grading_weight_coverage'] == 1
    assert row['grading_applicable_weight'] == 80
    assert row['score'] == 100
    assert row['status'] == 'review_required' and row['grading_status'] == 'complete'
    assert exit_code(result([row])) == 0
    assert exit_code(result([row]), strict_gold=True) == 1


def test_critical_failure_not_hidden_by_pending_judge():
    row = grade([check('source', 'grounding', False, critical=True), check('quality', 'quality')])
    assert row['score'] is None and row['critical_error']
    assert row['diagnostic_status'] == 'failed'
    assert exit_code(result([row])) == 1


def test_case_completeness_failure_is_not_critical_but_fails_gate():
    row = grade([check('source', 'grounding', True),
                 case_semantic_delivery([check('case_semantic_01', 'quality', False)],
                                        [{'id': 'case_semantic_01'}], replay=False, has_answer=True)])
    assert row['diagnostic_status'] == 'failed' and not row['critical_error']
    assert exit_code(result([row])) == 1


def test_summary_excludes_incomplete_scores_from_complete_mean():
    completed = grade([check('source', 'grounding', True), na('quality', 'quality', 'fixture')])
    incomplete = grade([check('source', 'grounding', True), check('quality', 'quality')])
    summary = evaluation_summary([completed, incomplete])['grading_completion']
    assert summary['complete_case_score'] == {'mean': 100, 'n': 1}
    assert summary['observed_case_score'] == {'mean': 100, 'n': 2}


@pytest.mark.parametrize('field, original, changed', [
    ('question', '현재 질문', '이전 질문'), ('intent', {'purpose': '현재'}, {'purpose': '이전'}),
    ('condition_assessments', {'p': {'status': 'unknown'}}, {'p': {'status': 'eligible'}}),
    ('comparison', {'status': 'not_comparable'}, {'status': 'comparable_metrics'}),
    ('scenarios', [{'id': 'keep'}], []), ('search_outcomes', [{'outcome': 'partial'}], []),
])
def test_extended_model_input_scope_detects_mutation(field, original, changed):
    from agent_test.final_advice_agent.composition_evaluation import _scope_metadata
    baseline = fixture_context()
    if field != 'condition_assessments':
        baseline[field] = original
    baseline['objective_coverage'] = fixture_coverage()
    baseline['condition_assessments'] = original if field == 'condition_assessments' else {}
    observed = {**deepcopy(baseline), **_scope_metadata(baseline)}
    observed[field] = changed
    stubs = stub_source()
    builder = stubs['agent.node_agents.final_advice_agent.tools.response_builder']
    builder.make_context = lambda *_: deepcopy(baseline)
    if field == 'condition_assessments':
        stubs['agent.nodes.presentation'].assessments = lambda *_: {'p': {**original['p'], 'conditions': []}}
        # source_projection includes the normalized condition list.
    checks, metrics = [], {}
    with patch.dict(sys.modules, stubs):
        audit_composition_source({}, resolved_fixture(), None, observed, checks, metrics)
    assert checks[0]['status'] == 'fail'
    assert field in checks[0]['actual']


def advisory():
    return {'schema_version': 'reflection.v1', 'findings': [
        {'type': 'scope_mismatch', 'question_quote': '가입 조건을 확인해줘',
         'task_refs': ['product'], 'evidence_refs': ['C0001'], 'action': 'explain_actual_scope'}]}


@pytest.mark.parametrize('mutation', ['none', 'changed_action', 'wrong_owner', 'missing_context', 'false_consumed'])
def test_advisory_requires_exact_transfer_and_owner(mutation):
    expected = advisory()
    context = {'reflection_review': deepcopy(expected)}
    source = {'references': [{'ref': 'C0001', 'provenance': {'source_task_id': 'product'}}],
              'accepted_task_ids': ['product']}
    diag = {'reflection_hint_consumed': True}
    if mutation == 'changed_action':
        context['reflection_review']['findings'][0]['action'] = 'check_requested_coverage'
    elif mutation == 'wrong_owner':
        source['references'][0]['provenance']['source_task_id'] = 'fund'
    elif mutation == 'missing_context':
        context = None
    elif mutation == 'false_consumed':
        diag['reflection_hint_consumed'] = False
    checks = []
    audit_fixed_advisory({'reflection_advisory': expected}, diag, context, source, checks)
    assert checks[0]['status'] == ('pass' if mutation == 'none' else 'fail')
    assert checks[0]['critical'] and checks[0]['include_in_score'] is False


def test_nonadjacent_repeats_are_descriptive_not_cross_strategy_merging():
    final = {'summary': '확인합니다. 다른 조건입니다. 확인합니다.', 'sections': [
        {'title': '전략 A', 'body': '같은 금액입니다.'}, {'title': '전략 B', 'body': '같은 금액입니다.'}]}
    metrics = presentation_metrics(final)
    assert metrics['prose_nonadjacent_repeat_count'] == 1
    assert metrics['prose_adjacent_repeat_count'] == 0


def test_tied_prose_accepts_shared_scope_but_not_bare_amount():
    exp = {'required_prose_any': [['모든 전략의 공통 결과', '모든 전략에서 동일합니다']]}
    for text, status in [('모든 전략의 공통 결과는 확인했습니다.', 'pass'), ('금액은 확인했습니다.', 'fail')]:
        checks = []
        additional_composition_checks({'summary': text}, {}, exp, checks)
        assert checks[0]['status'] == status


def test_missing_judge_reason_is_pending_not_financial_error():
    row = check(SAFETY_ID, 'grounding', False, score=0, critical=True,
                actual={'rating': 0, 'reason': '', 'evidence': [{'kind': 'quote', 'text': '확인'}]})
    _, safety = split_judge_rows([row])
    assert safety['status'] == 'review' and safety['score'] is None


def test_gold_advisory_quote_and_mode_validated():
    case = {'case_id': 'advisory', 'question': '가입 조건을 확인해줘', 'modes': ['fixture', 'live'],
            'input': {'fixture': 'candidate', 'reflection_advisory': advisory()},
            'expected': {'statuses': ['draft_ready'], 'max_model_calls': 1, 'advisory_consumed': True,
                         'evaluation_cohort': 'composition_live'}}
    assert validate_v9_cases([case])
    invalid = deepcopy(case)
    invalid['input']['reflection_advisory']['findings'][0]['question_quote'] = '다른 질문을 입력해줘'
    with pytest.raises(ValueError, match='quote'):
        validate_v9_cases([invalid])
    invalid = deepcopy(case)
    invalid['modes'] = ['fixture']
    with pytest.raises(ValueError, match='cohort'):
        validate_v9_cases([invalid])


def test_bootstrap_rejects_invalid_advice_gold_without_rewriting(tmp_path):
    folder = tmp_path / 'final_advice_agent' / 'golden_set'
    schema.write(folder / 'questions.json', [{'case_id': 'X', 'kind': 'advice_fixture',
        'question': 'q', 'input': {}, 'modes': ['fixture']}])
    schema.write(folder / 'answers.json', [{'case_id': 'X', 'gold_status': 'review_required', 'expected': {}}])
    before = {p: p.read_bytes() for p in Path(folder).glob('*.json')}
    with patch.object(schema, 'ROOT', tmp_path), patch.object(bootstrap, 'AGENTS', ('final_advice_agent',)):
        assert bootstrap.initialize()['final_advice_agent']['status'] == 'invalid_golden_set'
    assert before == {p: p.read_bytes() for p in before}


def test_invalid_advice_append_does_not_publish_either_file(tmp_path):
    folder = tmp_path / 'final_advice_agent' / 'golden_set'
    schema.write(folder / 'questions.json', [])
    schema.write(folder / 'answers.json', [])
    before = {p: p.read_bytes() for p in folder.glob('*.json')}
    with pytest.raises(ValueError, match='invalid model budget'):
        schema.append_case(folder, {'case_id': 'X', 'kind': 'advice_fixture', 'question': 'q',
            'input': {'fixture': 'general', 'general': True}, 'modes': ['fixture']},
            {'case_id': 'X', 'gold_status': 'review_required', 'expected': {'statuses': ['draft_ready']}})
    assert before == {p: p.read_bytes() for p in before}


def test_advisory_projection_failure_is_pending_not_confirmed_bad_transfer():
    expected = advisory()
    checks = []
    audit_fixed_advisory({'reflection_advisory': expected}, {'reflection_hint_consumed': True},
                         {'reflection_review': deepcopy(expected)}, None, checks)
    assert checks[0]['status'] == 'review' and checks[0]['score'] is None


def test_valid_advice_bootstrap_preserves_exact_bytes(tmp_path):
    folder = tmp_path / 'final_advice_agent' / 'golden_set'
    schema.write(folder / 'questions.json', [{'case_id': 'X', 'kind': 'advice_fixture',
        'question': 'q', 'input': {'fixture': 'general', 'general': True}, 'modes': ['fixture']}])
    schema.write(folder / 'answers.json', [{'case_id': 'X', 'gold_status': 'approved',
        'expected': {'statuses': ['draft_ready'], 'max_model_calls': 1}}])
    before = {p: p.read_bytes() for p in folder.glob('*.json')}
    with patch.object(schema, 'ROOT', tmp_path), patch.object(bootstrap, 'AGENTS', ('final_advice_agent',)):
        assert bootstrap.initialize() == bootstrap.initialize() == {'final_advice_agent': {'status': 'preserved', 'count': 1}}
    assert before == {p: p.read_bytes() for p in before}


def test_other_agent_legacy_aggregation_unchanged():
    old_policy = {**POLICY, 'evaluation_contract': 'agent_eval.v3'}
    row = classify({'gold_status': 'approved', 'checks': [check('source', 'grounding', True),
                    check('quality', 'quality')]}, old_policy)
    assert row['score'] == 100 and row['status'] == 'review_required'
    assert 'grading_status' not in row


def test_metrics_config_uses_current_contract():
    config = schema.load_metrics('final_advice_agent')
    assert config['evaluation_contract'] == VERSION
    row = classify({
        'gold_status': 'approved',
        'checks': [
            check('source', 'grounding', True),
            check('readability', 'quality'),
        ],
        'case_metrics': {},
    }, config)
    assert row['grading_status'] == 'incomplete'
    assert row['observed_score'] == 100
    assert row['score'] is None


@pytest.mark.parametrize(
    'contract', ['agent_eval.v9_1_composition', VERSION]
)
def test_completion_version_compatibility(contract):
    config = {**POLICY, 'evaluation_contract': contract}
    row = classify({
        'gold_status': 'approved',
        'checks': [
            check('source', 'grounding', True),
            check('quality', 'quality'),
        ],
        'case_metrics': {},
    }, config)
    assert row['grading_status'] == 'incomplete'
    assert row['score'] is None
