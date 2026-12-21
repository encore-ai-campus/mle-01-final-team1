"""Offline deterministic retry admission and State tests; no live models/DB."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.graph.execution_policy import ExecutionBudget, task_scope
from agent.graph.fixed_retry import reset_for_retry, retry_roots
from agent.node_agents.reflection.contracts import Settings
from agent.node_agents.reflection.graph_stage import run_stage
from agent.node_agents.reflection.node import _identity, take_advisory
from agent.node_agents.reflection.repair import evaluate_repair

SIGNAL = 'FUND_METRIC_VALUE_MISMATCH'
ACTIVE = Settings('active', 'fixture', 5)


def budget(**kwargs):
    return ExecutionBudget(**{'seconds': 120, 'max_calls': 8,
                              'terminal_seconds': 15, 'terminal_calls': 1, **kwargs})


def fixture():
    tasks = [{'task_id': tid, 'run_id': 'run_' + tid, 'agent': 'fund', 'status': 'completed',
              'scenario_id': None, 'depends_on': deps, 'objective': 'fixture'}
             for tid, deps in [('bad', []), ('dependent', ['bad']), ('other', [])]]
    results = {t['task_id']: {'task_id': t['task_id'], 'run_id': t['run_id'], 'plan_revision': 1,
                            'scenario_id': None, 'status': 'completed', 'summary': '', 'data': {},
                            'evidence_refs': [], 'warnings': [], 'needed_fields': []} for t in tasks}
    reviews = {t['task_id']: {'target_run_id': t['run_id'], 'acceptance': {'status': 'passed', 'issues': []}}
               for t in tasks}
    state = {'consultation_id': 'consultation_fixture', 'turn_id': 'turn_fixture',
             'execution_plan': {'revision': 1, 'tasks': tasks}, 'agent_results': results,
             'review_results': reviews, 'workflow_report': {'stages': [], 'replans': []}}
    resolved = SimpleNamespace(accepted=results, omissions=[{'task_id': 'bad', 'code': SIGNAL}])
    return state, resolved


def reject(state, task, output):
    return ['native structural proof']


def forbidden(*args, **kwargs):
    pytest.fail('unexpected optional operation')


def run(data, *, validate=reject, mode='active', request_budget=None, **kwargs):
    state, resolved = data
    return evaluate_repair(state, resolved, mode=mode, validate=validate,
                           budget=request_budget if request_budget is not None else budget(),
                           fixed_plan_retries=kwargs.pop('fixed_plan_retries', True), **kwargs)


def test_confirmed_repair_uses_native_fixed_retry_and_preserves_independent_runs():
    data = fixture(); state = data[0]; before = deepcopy(state); calls = []
    def check(s, task, output):
        calls.append(task['task_id'])
        return reject(s, task, output)
    reviews, retry, diag = run(data, validate=check)
    assert retry and diag['status'] == 'retry_admitted'
    assert calls == ['bad'] and state == before
    assert diag['confirmed_count'] == 1 and diag['affected_count'] == 2
    assert reviews['bad']['acceptance']['status'] == 'revise'
    assert reviews['dependent']['acceptance']['status'] == 'needs_check'
    assert reviews['other'] == state['review_results']['other']
    snapshot = {**state, 'review_results': reviews}
    roots = retry_roots(snapshot, 'review_rejected')
    assert roots == ['bad']
    patch, old_runs = reset_for_retry(snapshot, roots, 'review_rejected')
    assert old_runs == {'bad': 'run_bad', 'dependent': 'run_dependent'}
    assert patch['execution_plan']['revision'] == 1 and patch['execution_plan']['review_retry_count'] == 1
    assert [t['status'] for t in patch['execution_plan']['tasks']] == ['pending', 'pending', 'completed']
    assert set(patch['agent_results']) == {'other'} and set(patch['review_results']) == {'other'}
    assert patch['agent_results']['other'] == state['agent_results']['other']
    assert patch['superseded_results']['run_bad']['issues'] == ['native structural proof']
    assert state == before


@pytest.mark.parametrize('code', ['FACT_NOT_VERIFIED', 'CANDIDATE_CALCULATION_OMITTED',
                                  'FUND_PARTIAL_CALCULATION', 'NOT_COMPARABLE', 'objective_gap'])
def test_normal_uncertainty_never_nominates_a_repair(code):
    data = fixture(); data[1].omissions[0]['code'] = code
    reviews, retry, diag = run(data, validate=forbidden)
    assert reviews is None and not retry and diag['status'] == 'no_integrity_signal'


@pytest.mark.parametrize('mode,fixed', [('off', True), ('active', False), ('shadow', False)])
def test_disabled_or_legacy_graph_never_audits(mode, fixed):
    reviews, retry, diag = run(fixture(), mode=mode, fixed_plan_retries=fixed, validate=forbidden)
    assert reviews is None and not retry and diag['status'] == 'not_applicable'


def test_shadow_does_not_write_or_retry():
    data = fixture(); before = deepcopy(data[0])
    reviews, retry, diag = run(data, mode='shadow')
    assert reviews is None and not retry and diag['status'] == 'shadow_confirmed'
    assert diag['would_retry'] and data[0] == before


@pytest.mark.parametrize('validation', [lambda *_: [], lambda *_: 'not a list', lambda *_: ['']])
def test_nomination_without_valid_native_confirmation_cannot_change_state(validation):
    data = fixture(); before = deepcopy(data[0])
    reviews, retry, diag = run(data, validate=validation)
    assert reviews is None and not retry and diag['status'] == 'not_confirmed'
    assert data[0] == before


def test_validator_exception_is_not_objective_proof():
    def fail(*args):
        raise RuntimeError('private exception')
    reviews, retry, diag = run(fixture(), validate=fail)
    assert reviews is None and not retry and diag['status'] == 'not_confirmed'
    assert 'private exception' not in str(diag)


@pytest.mark.parametrize('change', ['run', 'review_run', 'revision', 'scenario', 'result_scope', 'partial', 'status'])
def test_stale_or_partial_result_is_not_repairable(change):
    data = fixture(); state, resolved = data
    task = state['execution_plan']['tasks'][0]; out = state['agent_results']['bad']
    if change == 'run': out['run_id'] = 'old'
    elif change == 'review_run': state['review_results']['bad']['target_run_id'] = 'old'
    elif change == 'revision': out['plan_revision'] = 0
    elif change == 'scenario': out['scenario_id'] = 'old'
    elif change == 'result_scope': resolved.accepted = {**resolved.accepted, 'bad': {**out, 'summary': 'other'}}
    elif change == 'partial': out['data']['partial_calculation'] = {'status': 'partial'}
    else: task['status'] = 'failed'
    reviews, retry, diag = run(data, validate=forbidden)
    assert reviews is None and not retry and diag['status'] == 'not_confirmed'


@pytest.mark.parametrize('reason', ['plan_limit', 'report_limit', 'previous_replan', 'connection_failure',
                                    'preexisting_reject', 'unavailable_dependent', 'no_reserve', 'no_time', 'no_budget'])
def test_confirmed_issue_with_no_safe_retry_only_rejects_affected_result(reason):
    state, resolved = fixture(); b = budget()
    if reason == 'plan_limit': state['execution_plan']['review_retry_count'] = 1
    elif reason == 'report_limit': state['workflow_report']['reflection_repair_attempted'] = True
    elif reason == 'previous_replan': state['workflow_report']['replans'] = [{'reason': 'review_rejected'}]
    elif reason == 'connection_failure': state['workflow_report']['connection_failure'] = {'stage': 'collector'}
    elif reason == 'preexisting_reject': state['review_results']['other']['acceptance'] = {'status': 'revise', 'issues': ['earlier']}
    elif reason == 'unavailable_dependent': state['execution_plan']['tasks'][1]['status'] = 'needs_input'
    elif reason == 'no_reserve': b = budget(terminal_calls=0)
    elif reason == 'no_time': b.deadline = b.start
    else: b = None
    before = deepcopy(state)
    reviews, retry, diag = evaluate_repair(state, resolved, mode='active', fixed_plan_retries=True,
                                           validate=reject, budget=b)
    assert not retry and diag['status'] == 'confirmed_no_retry'
    assert reviews['bad']['acceptance']['status'] == 'revise'
    assert reviews['other'] == before['review_results']['other'] and state == before


def test_actual_observed_retry_cost_reserves_answer_call():
    b = budget(max_calls=3)
    with task_scope(b, 'run_bad'):
        b.reserve('fund', 1)
        b.reserve('fund', 1)
    reviews, retry, diag = run(fixture(), request_budget=b)
    assert not retry and diag['reason'] == 'FINAL_ADVICE_RESERVE'
    assert reviews['bad']['acceptance']['status'] == 'revise'
    assert b.report()['llm_calls'] == 2
    b.reserve('final_advice', 1)  # still available; optional repair did not spend it


def test_scope_and_dependency_closure_no_unrelated_rerun():
    data = fixture()
    data[1].omissions.append({'task_id': 'dependent', 'code': SIGNAL})
    reviews, retry, diag = run(data)
    assert retry and diag['confirmed_count'] == 2 and diag['affected_count'] == 2
    snapshot = {**data[0], 'review_results': reviews}
    patch, old_runs = reset_for_retry(snapshot, retry_roots(snapshot, 'review_rejected'), 'review_rejected')
    assert set(old_runs) == {'bad', 'dependent'} and set(patch['agent_results']) == {'other'}


def stage_inputs(data, **kwargs):
    state, resolved = data
    def repair(*args, **options):
        return evaluate_repair(*args, validate=reject, **options)
    return dict(settings=ACTIVE, fixed_plan_retries=True, budget=budget(),
                resolve=lambda *a, **k: resolved, prepare_resolved=lambda *_: None,
                repair_evaluator=repair, **kwargs)


def test_graph_stage_retry_no_semantic_call_no_stale_handoff():
    data = fixture(); state = data[0]
    state['reflection_advisory'] = {'old': True}
    before = deepcopy(state)
    update, retry = run_stage(state, **stage_inputs(data, semantic_review=forbidden))
    assert retry and update['reflection_advisory'] is None and state == before
    assert set(update) == {'reflection_advisory', 'workflow_report', 'review_results'}
    report = update['workflow_report']
    assert report['reflection']['decision'] == 'REPAIR'
    assert report['reflection']['model_attempts'] == 0 and report['reflection_repair_attempted']
    assert report['reflection_repair']['status'] == 'retry_admitted'


def test_graph_stage_semantic_finding_never_controls_retry():
    data = fixture(); data[1].omissions.clear()
    advisory = {'identity': _identity(data[0]), 'review': {'schema_version': 'reflection.v1', 'findings': [{}]}}
    def semantic(*args, **kwargs):
        return advisory, {'execution': 'reviewed', 'reason': 'REVIEW_COMPLETE', 'model_attempts': 1}
    update, retry = run_stage(data[0], **stage_inputs(data, semantic_review=semantic))
    assert not retry and 'review_results' not in update
    assert update['workflow_report']['reflection']['decision'] == 'ADVISORY'


def test_graph_stage_after_retry_reuses_same_resolution_no_second_repair():
    data = fixture(); state, resolved = data; resolved.omissions.clear()
    state['workflow_report']['reflection_repair_attempted'] = True
    state['workflow_report']['reflection_repair'] = {'status': 'retry_admitted'}
    state['execution_plan']['review_retry_count'] = 1
    calls = []
    def resolver(*args, **kwargs):
        calls.append('resolve'); return resolved
    def prepare(s, r):
        assert r is resolved; calls.append('prepare'); return ('prepared', None, {})
    def semantic(s, **kwargs):
        assert kwargs['prepare'](s, general=False)[0] == 'prepared'
        return None, {'execution': 'reviewed', 'reason': 'REVIEW_COMPLETE', 'model_attempts': 1}
    params = stage_inputs(data, semantic_review=semantic)
    params.update(resolve=resolver, prepare_resolved=prepare)
    update, retry = run_stage(state, **params)
    assert calls == ['resolve', 'prepare'] and not retry
    assert update['workflow_report']['reflection_repair']['status'] == 'retry_admitted'
    assert update['workflow_report']['reflection']['decision'] == 'PASS'


def test_graph_stage_resolver_failure_leaves_original_path_intact():
    data = fixture()
    def broken(*args, **kwargs):
        raise ValueError('private invalid data')
    params = stage_inputs(data, semantic_review=forbidden); params['resolve'] = broken
    update, retry = run_stage(data[0], **params)
    assert not retry and update['reflection_advisory'] is None and 'review_results' not in update
    assert update['workflow_report']['reflection']['execution'] == 'unavailable'
    assert 'private invalid data' not in str(update)


def test_advisory_invalidated_when_acceptance_changes_without_run_change():
    state, _ = fixture()
    state['reflection_advisory'] = {'identity': _identity(state), 'review': {'schema_version': 'reflection.v1', 'findings': [{}]}}
    assert take_advisory(state) is not None
    state['review_results']['bad']['acceptance']['status'] = 'revise'
    assert take_advisory(state) is None


def test_native_candidate_public_reference_uses_actual_scenario_identity():
    from agent.node_agents.reflection.context import project, ProjectionUnavailable
    from test_adaptive_reflection import scenario_fixture
    state, resolved, context = scenario_fixture('comparable_metrics')
    resolved.items['C0001'] = {'kind': 'C',
        'payload': {'source_task_id': 'keep', 'source_run_id': 'run_keep', 'candidate_id': 'candidate'},
        'internal': {'source': {'source_task_id': 'keep', 'source_run_id': 'run_keep', 'scenario_id': 'keep'}}}
    context['references'].append({'kind': 'C', 'ref': 'C0001', 'name': 'fixture', 'scenario_id': 'keep'})
    item = project(state, resolved, context)['references'][-1]
    assert item['task_id'] == 'keep' and item['scenario_id'] == 'keep'
    resolved.items['C0001']['internal']['source']['scenario_id'] = 'switch'
    with pytest.raises(ProjectionUnavailable):
        project(state, resolved, context)


def test_default_runtime_repairs_confirmed_integrity_even_without_model(monkeypatch):
    for key in ('OPENAI_API_KEY', 'SUPERVISOR_PLANNING_MODEL', 'OPENAI_MODEL', 'REFLECTION_MODE',
                'REFLECTION_OPENAI_MODEL', 'REFLECTION_TIMEOUT_SECONDS'):
        monkeypatch.delenv(key, raising=False)
    data = fixture()
    params = stage_inputs(data, semantic_review=forbidden, allow_live_model=False)
    params.pop('settings')
    update, retry = run_stage(data[0], **params)
    assert retry and update['workflow_report']['reflection']['mode'] == 'active'
    assert update['workflow_report']['reflection']['decision'] == 'REPAIR'
    assert update['review_results']['bad']['acceptance']['status'] == 'revise'
    assert update['review_results']['other']['acceptance']['status'] == 'passed'
