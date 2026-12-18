"""Scoped evaluator regressions. No model, database, or external calls."""
from copy import deepcopy
from unittest.mock import patch

from ..common.metrics import check
from .delivery_audit import (delivery_breakdown, delivery_metrics, has_user_answer,
                             presence_check)
from .judge_scope import audit_semantic_rows, canonical_prose_evidence, prose_observation, semantic_checks


CRITERION = {'id': 'case_semantic_01', 'group': 'quality', 'description': 'test criterion', 'critical': True}
PROSE = {'summary': 'A confirmed conditional result.',
         'sections': [{'title': 'Result', 'body': 'A is lower than B.', 'metrics': [{'value': 2}]}],
         'warnings': ['Only a projection.']}
ACTUAL = {'final_advice': PROSE, 'diagnostics': {'code': 'ok'}}


def evidence(path='/final_advice/summary', text='confirmed conditional result'):
    return {'path': path, 'kind': 'quote', 'text': text, 'value_json': None}


def row(items, *, rating=1, verified=False):
    result = {'id': CRITERION['id'], 'rating': rating, 'evidence': items, 'reason': 'test'}
    return check(CRITERION['id'], CRITERION['group'], rating == 2 if verified else None,
                 expected=CRITERION['description'], actual=result, critical=True,
                 score=rating / 2 if verified else None,
                 note='semantic judge: JSON pointer verified' if verified else
                 'Judge evidence invalid or unobservable; human review')


def audit(r):
    return audit_semantic_rows([r], {'judge_status': 'review' if r['status'] == 'review' else 'scored',
                                     'judge_calls': 1, 'judge_invalid_evidence_count': int(r['status'] == 'review')},
                               ACTUAL, [CRITERION])


def test_projection_keeps_indices_and_exact_strings():
    final = deepcopy(PROSE)
    final['sections'].insert(0, {'metrics': [3]})
    original = deepcopy(final)
    observed = prose_observation(final)
    assert observed == {'final_advice': {'summary': PROSE['summary'], 'sections': [
        {}, {'title': 'Result', 'body': 'A is lower than B.'}], 'warnings': PROSE['warnings']}}
    assert final == original


def test_exact_outer_prefix_repair_preserves_negative_rating_and_raw_evidence():
    source = row([evidence('/actual/final_advice/summary')], rating=1)
    graded, obs = audit(source)
    assert graded[0]['status'] == 'fail' and graded[0]['score'] == 0.5
    assert graded[0]['critical'] is True
    assert graded[0]['actual']['evidence'][0]['path'] == '/final_advice/summary'
    assert graded[0]['original_evidence'][0]['path'] == '/actual/final_advice/summary'
    assert source['actual']['evidence'][0]['path'] == '/actual/final_advice/summary'
    assert obs['judge_evidence_repaired_count'] == 1
    assert obs['judge_original_invalid_evidence_count'] == 1
    assert obs['judge_invalid_evidence_count'] == 0
    assert obs['judge_status'] == 'scored'


def test_wrong_quote_or_wrong_path_not_repaired():
    for item in (evidence('/actual/final_advice/summary', 'invented quote'),
                 evidence('/actual/final_advice/sections/2/body'),
                 evidence('/actual/actual/final_advice/summary'),
                 evidence('/actual/final_advice/sections/00/body')):
        graded, obs = audit(row([item], rating=2))
        assert graded[0]['status'] == 'review' and graded[0]['score'] is None
        assert obs['judge_evidence_repaired_count'] == 0


def test_no_search_across_prose_and_no_nonstring_or_empty_values():
    for item in (evidence('/final_advice/sections/0/body', 'confirmed conditional result'),
                 {'path': '/final_advice/summary', 'kind': 'value', 'text': None, 'value_json': 'true'},
                 {'path': '/final_advice/summary', 'kind': 'value', 'text': None, 'value_json': '""'}):
        assert canonical_prose_evidence(ACTUAL, {'evidence': [item]}) == (None, False)


def test_structured_or_mixed_evidence_never_becomes_prose_score():
    metric = {'path': '/final_advice/sections/0/metrics/0/value', 'kind': 'value', 'text': None, 'value_json': '2'}
    for items in ([metric], [evidence(), metric], [evidence('/diagnostics/code', 'ok')]):
        graded, obs = audit(row(items, verified=True, rating=2))
        assert graded[0]['status'] == 'review' and graded[0]['score'] is None
        assert obs['judge_prose_scope_review_count'] == 1


def test_review_without_repair_does_not_override_common_rejection():
    graded, obs = audit(row([evidence()], rating=2))
    assert graded[0]['score'] is None and obs['judge_status'] == 'review'


def test_provider_error_and_disabled_judge_do_not_get_a_score():
    pending = [row([evidence('/actual/final_advice/summary')])]
    for status in ('error', 'unavailable', None):
        assert audit_semantic_rows(pending, {'judge_status': status}, ACTUAL, [CRITERION])[0] == pending


def test_duplicate_or_missing_ratings_are_pending():
    for rows in ([], [row([evidence()], verified=True)] * 2):
        graded, obs = audit_semantic_rows(rows, {'judge_status': 'scored'}, ACTUAL, [CRITERION])
        assert len(graded) == 1 and graded[0]['status'] == 'review'
        assert obs['judge_status'] == 'review'


def test_wrapper_calls_common_judge_once():
    with patch('agent_test.final_advice_agent.judge_scope.common_semantic_checks',
               return_value=([row([evidence()], verified=True, rating=2)], {'judge_status': 'scored', 'judge_calls': 1})) as judge:
        graded, obs = semantic_checks({}, ACTUAL, [CRITERION], enabled=True, model='test')
    judge.assert_called_once()
    assert graded[0]['score'] == 1.0 and obs['judge_calls'] == 1


def test_answer_presence_is_a_gate_not_weighted_duplicate():
    expected = {'statuses': ['draft_ready', 'partial']}
    for missing in ({}, {'sections': [{'title': 'No body'}]}, {'summary': '   ', 'warnings': ['Warning']}):
        assert not has_user_answer(missing)
        c = presence_check(expected, {'status': 'draft_ready', 'final_advice': missing})
        assert c['status'] == 'fail' and c['critical'] and c['include_in_score'] is False
    assert presence_check(expected, {'status': 'partial', 'final_advice': PROSE})['status'] == 'pass'
    negative = {'statuses': ['blocked']}
    assert presence_check(negative, {'status': 'blocked', 'final_advice': {}})['status'] == 'pass'
    assert presence_check(negative, {'status': 'blocked', 'final_advice': PROSE})['status'] == 'fail'
    assert delivery_metrics(negative, {'status': 'failed'}, {})['expected_no_answer_respected'] == 0.0


def test_conditional_metrics_do_not_turn_cascade_failures_into_passes():
    expected = {'statuses': ['draft_ready']}
    original = {'metric_coverage': 0.0, 'numerical_accuracy': 0.0, 'candidate_preservation_rate': 0.0}
    missing = {'status': 'failed', 'final_advice': {}, 'diagnostics': {'code': 'GUARD', 'error_details': {'reason': 'number'}}}
    delivered = {'status': 'draft_ready', 'final_advice': PROSE}
    assert delivery_metrics(expected, missing, original)['numerical_accuracy_given_answer'] is None
    assert delivery_metrics(expected, delivered, {'numerical_accuracy': 0.0})['numerical_accuracy_given_answer'] == 0.0
    assert original['numerical_accuracy'] == 0.0
    rows = [{'expected': expected, 'actual': missing, 'case_metrics': original, 'critical_error': True},
            {'expected': expected, 'actual': delivered, 'case_metrics': {'numerical_accuracy': 1.0}},
            {'expected': expected, 'actual': {}, 'status': 'not_run'},
            {'expected': {'statuses': ['blocked']}, 'actual': {'status': 'blocked'}}]
    summary = delivery_breakdown(rows)
    assert summary['conditional_metrics']['numerical_accuracy']['all'] == {'mean': 0.5, 'n': 2}
    assert summary['conditional_metrics']['numerical_accuracy']['given_answer'] == {'mean': 1.0, 'n': 1}
    assert summary['delivery_outcomes'] == {'expected_answer_missing': 1, 'expected_answer_delivered': 1,
                                            'not_executed': 1, 'expected_no_answer': 1}
    assert summary['attempted_expected_answer_cases'] == 2
    assert summary['expected_answer_generation_rate_attempted'] == 0.5
    assert summary['missing_answer_diagnostics'] == [{'code': 'GUARD', 'reason': 'number', 'n': 1}]
