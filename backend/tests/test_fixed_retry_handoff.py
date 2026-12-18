"""Pure retry and handoff contracts, independent of live model/provider access."""
from copy import deepcopy
from types import SimpleNamespace
from time import monotonic

import pytest

from agent.graph.advice_handoff import recipe_paths, project_bindings
from agent.graph.execution_policy import ExecutionBudget, budget_scope, task_scope
from agent.graph.fixed_retry import affected_tasks, retry_capacity, retry_roots, reset_for_retry


def task(tid, status, deps=()):
    return {'task_id': tid, 'agent': 'fund', 'objective': tid, 'scenario_id': None,
            'status': status, 'run_id': 'run_' + tid if status != 'skipped' else None,
            'depends_on': list(deps)}


def state():
    tasks = [task('good', 'completed'), task('root', 'completed'), task('child', 'skipped', ['root']),
             task('permanent', 'failed'), task('missing', 'needs_input')]
    results = {t['task_id']: {'task_id': t['task_id'], 'run_id': t['run_id'], 'plan_revision': 1,
              'scenario_id': None, 'status': t['status'], 'summary': 'fixture', 'data': {},
              'evidence_refs': [], 'warnings': [], 'needed_fields': []}
               for t in tasks if t['run_id']}
    results['permanent']['warnings'] = ['E2E_INJECTED_FAILURE']
    reviews = {'good': {'target_run_id': 'run_good', 'acceptance': {'status': 'passed', 'issues': []}},
               'root': {'target_run_id': 'run_root', 'acceptance': {'status': 'revise', 'issues': ['fixture']}}}
    return {'consultation_id': 'c', 'turn_id': 't', 'phase': 'executing',
            'execution_plan': {'revision': 1, 'review_retry_count': 0, 'tasks': tasks},
            'agent_results': results, 'review_results': reviews, 'workflow_report': {'tasks': {}}}


def test_fixed_retry_keeps_same_plan_and_accepted_runs():
    s = state(); before = deepcopy(s)
    roots = retry_roots(s, 'review_rejected')
    assert roots == ['root']
    patch, runs = reset_for_retry(s, roots, 'review_rejected')
    assert s == before
    assert patch['execution_plan']['revision'] == 1
    assert patch['execution_plan']['review_retry_count'] == 1
    assert set(runs) == {'root', 'child'}
    new = {t['task_id']: t for t in patch['execution_plan']['tasks']}
    assert new['root']['status'] == new['child']['status'] == 'pending'
    assert new['good'] == before['execution_plan']['tasks'][0]
    assert patch['agent_results']['good'] == before['agent_results']['good']
    assert patch['review_results']['good'] == before['review_results']['good']
    assert patch['superseded_results']['run_root']['issues'] == ['fixture']
    assert 'root' not in patch['agent_results'] and 'root' not in patch['review_results']
    assert all({k:v for k,v in a.items() if k not in ('status','run_id')} ==
               {k:v for k,v in b.items() if k not in ('status','run_id')}
               for a,b in zip(before['execution_plan']['tasks'], patch['execution_plan']['tasks']))


def test_only_retryable_envelope_failure_is_selected():
    s = state()
    assert retry_roots(s, 'execution_blocked') == []
    s['agent_results']['permanent']['warnings'] = ['INVALID_AGENT_OUTPUT']
    assert retry_roots(s, 'execution_blocked') == ['permanent']
    with pytest.raises(ValueError, match='NOT_AUTHORIZED'):
        reset_for_retry(s, ['missing'], 'execution_blocked')


def test_retry_budget_uses_affected_work_not_total_spent():
    s = state()
    budget = ExecutionBudget(seconds=60, max_calls=8, terminal_seconds=15, terminal_calls=1)
    with budget_scope(budget), task_scope(budget, 'run_good'):
        for _ in range(5):
            budget.reserve('fund', 10)
    with budget_scope(budget), task_scope(budget, 'run_root'):
        budget.reserve('fund', 10)
    budget.start -= 31
    budget.deadline -= 31
    assert not budget.can_replan()  # legacy would repeat all 6 calls and all elapsed work
    assert retry_capacity(budget, s['execution_plan'], ['root'])
    budget.reserve('fund', 1)
    assert not retry_capacity(budget, s['execution_plan'], ['root'])
    assert budget.report()['task_costs']['run_root']['llm_calls'] == 1


def test_deterministic_retry_uses_no_llm_slot():
    s = state(); b = ExecutionBudget(seconds=60, max_calls=2, terminal_seconds=10, terminal_calls=1)
    with task_scope(b, 'run_root'):
        pass
    b.reserve('decision', 1)
    assert retry_capacity(b, s['execution_plan'], ['root'])
    assert b.report()['task_costs']['run_root']['llm_calls'] == 0


def test_parallel_timing_estimates_do_not_sum_independent_workers():
    b = ExecutionBudget(seconds=60, max_calls=8, terminal_seconds=15, terminal_calls=1)
    for run in ('run_a', 'run_b'):
        b.task_elapsed(run, monotonic() - 10)
    b.start -= 29
    b.deadline -= 29
    plan = {'revision': 1, 'tasks': [task('a', 'completed'), task('b', 'completed')]}
    assert retry_capacity(b, plan, ['a', 'b'], concurrency=2)
    assert not retry_capacity(b, plan, ['a', 'b'], concurrency=1)
    assert len(affected_tasks(plan, ['a'])) == 1


def test_recipe_path_projects_expansion_without_guessing():
    selected = SimpleNamespace(semantic_selection=SimpleNamespace(locked_diagnostics={
        'paths': [{'template_id': 'saving_recommendation', 'task_ids': ['lookup','fund']},
                  {'template_id': 'policy_lookup', 'task_ids': ['policy']}]}))
    paths = recipe_paths(selected)
    tasks = [task('lookup','completed'), {**task('candidate_a','pending',['lookup']),
              'candidate_scope': {'template_task_id':'fund'}}, task('policy','completed')]
    plan = {'revision': 2, 'tasks': tasks}
    s = {'consultation_id':'c','turn_id':'t'}
    known = {'saving_recommendation', 'policy_lookup'}
    bind = project_bindings(s, plan, paths, known)
    assert bind['plan_revision'] == 2
    assert bind['bindings'][0]['task_ids'] == ['lookup','candidate_a']
    assert bind['bindings'][0]['template_id'] == 'saving_recommendation'
    assert bind['bindings'][1]['task_ids'] == ['policy']
    assert project_bindings(s, {**plan,'tasks':[*tasks,task('unknown','pending')]}, paths, known) is None
    assert project_bindings(s, plan, paths + [paths[0]], known) is None


def test_branch_identity_binding_and_shared_dependencies():
    s = {'consultation_id':'c','turn_id':'t','scenario_state':{'scenarios':[{'id':'a'},{'id':'b'}]}}
    plan = {'revision':1, 'tasks':[task('shared','completed'),
             {**task('first','completed',['shared']), 'scenario_id':'a'},
             {**task('second','completed',['shared']), 'scenario_id':'b'}]}
    result = project_bindings(s, plan, [{'template_id':'calculation','task_ids':['first','second']}], {'calculation'})
    assert [b['scenario_id'] for b in result['bindings']] == ['a','b']
    assert len({b['template_instance_id'] for b in result['bindings']}) == 2
