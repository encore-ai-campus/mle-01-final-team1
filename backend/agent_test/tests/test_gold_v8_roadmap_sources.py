"""Offline regression: same metric name from two roadmap rows is not ambiguous."""
from copy import deepcopy

from agent_test.final_advice_agent.roadmap_metric_sources import fund_metric_source_rows


def fixture():
    return {'scenario_id': None, 'evidence_refs': ['ev'], 'data': {
        'result_schema_version': 'fund.v3', 'as_of': '2026-11-30',
        'metrics': [{'name': 'unallocated_monthly_budget_krw', 'value': 0}],
        'calculations': [{'alias': 'calc', 'tool': 'allocate_goal_budget', 'status': 'completed',
                          'evidence_ref': 'ev', 'data': {'roadmap': [
                              {'goal_ref': 'travel', 'monthly_allocation_krw': 200000, 'months': 12},
                              {'goal_ref': 'moving', 'monthly_allocation_krw': 500000, 'months': 24}]}}],
        'calculation_evidence': {'ev': {'result_alias': 'calc', 'tool': 'allocate_goal_budget', 'inputs': {}}}}}


def test_two_goals_are_source_bound():
    rows = list(fund_metric_source_rows(fixture()))
    assert rows[0] == {'name': 'unallocated_monthly_budget_krw', 'value': 0}
    assert [(r['goal_ref'], r['source_path'], r['value'], r['unit'], r['value_kind']) for r in rows[1:]] == [
        ('travel', 'data.roadmap.0.monthly_allocation_krw', 200000, 'KRW/month', 'planned'),
        ('moving', 'data.roadmap.1.monthly_allocation_krw', 500000, 'KRW/month', 'planned')]


def test_missing_evidence_or_duplicate_calculation_never_projects_roadmap():
    raw = fixture()
    raw['data']['calculation_evidence'] = {}
    assert len(list(fund_metric_source_rows(raw))) == 1
    raw = fixture()
    raw['data']['calculations'].append(deepcopy(raw['data']['calculations'][0]))
    assert len(list(fund_metric_source_rows(raw))) == 1


def test_assumed_scenario_preserves_basis():
    raw = fixture()
    raw['scenario_id'] = 'case_a'
    assert all(r['value_kind'] == 'assumed' and r['scenario_id'] == 'case_a'
               for r in list(fund_metric_source_rows(raw))[1:])


def test_real_evaluator_rejects_swapped_goal_values():
    from agent_test.final_advice_agent.evaluator import _metric_checks

    out = fixture()
    out.update(task_id='fund', run_id='run', plan_revision=1)
    state = {'execution_plan': {'tasks': [{'task_id': 'fund', 'agent': 'fund'}]},
             'agent_results': {'fund': out}}
    rules = [{**r, 'source_task_id': 'fund', 'source_run_id': 'run'}
             for r in list(fund_metric_source_rows(out))[1:]]
    final = {'sections': [{'metrics': deepcopy(rules)}]}
    checks, metrics = [], {}
    _metric_checks(state, final, {'metric_values': rules}, checks, metrics)
    assert all(c['status'] == 'pass' for c in checks)
    final['sections'][0]['metrics'][0]['value'] = 500000
    checks, metrics = [], {}
    _metric_checks(state, final, {'metric_values': rules}, checks, metrics)
    assert any(c['status'] == 'fail' for c in checks)
    assert metrics['numerical_accuracy'] == 0.5
