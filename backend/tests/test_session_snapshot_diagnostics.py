"""Why a turn could not be kept for a historical explanation; codes only, no values."""
from unittest.mock import patch

import api.consultation_sessions as sessions


def turn(*, review='passed', status='completed', scenario=None, facts=()):
    task = {'task_id': 't1', 'run_id': 'r1', 'scenario_id': None, 'agent': 'policy', 'status': status}
    out = {'task_id': 't1', 'run_id': 'r1', 'scenario_id': None, 'plan_revision': 1, 'status': 'completed',
           'data': {'facts': list(facts)}}
    return {'final_advice': {'validation': 'passed', 'advice_id': 'a1', 'summary': '요약'},
            'scenario_state': scenario, 'execution_plan': {'revision': 1, 'tasks': [task]},
            'agent_results': {'t1': out},
            'review_results': {'t1': {'target_run_id': 'r1', 'acceptance': {'status': review}}}}


def noted(result):
    with patch.object(sessions, '_note_snapshot') as note:
        snapshot = sessions._verified_snapshot(result, {'candidate_cards': []})
    return snapshot, note.call_args


def test_verified_turn_is_noted_as_kept():
    snapshot, call = noted(turn())
    assert 'verified_state' in snapshot and call.args == ('SNAPSHOT_VERIFIED',)


def test_each_blocker_has_its_own_code():
    _, call = noted(turn(review='revise'))
    assert call.args == ('SNAPSHOT_REVIEW_NOT_PASSED',) and call.kwargs['agent'] == 'policy'
    _, call = noted(turn(status='failed'))
    assert call.args == ('SNAPSHOT_TASK_NOT_TERMINAL',)
    _, call = noted(turn(facts=[{'source_kind': 'user_report'}]))
    assert call.args == ('SNAPSHOT_CONTRACT_FACT',)
    _, call = noted(turn(scenario={'scenarios': []}))
    assert call.args == ('SNAPSHOT_SCENARIO_STATE',)


def test_oversized_state_is_named():
    with patch.object(sessions, 'MAX_STATE_BYTES', 300):
        snapshot, call = noted(turn())
    assert 'verified_state' not in snapshot and call.args == ('SNAPSHOT_TOO_LARGE',)


def test_unverified_advice_is_named():
    result = turn(); result['final_advice']['validation'] = 'failed'
    snapshot, call = noted(result)
    assert snapshot is None and call.args == ('SNAPSHOT_ADVICE_NOT_VERIFIED',)
