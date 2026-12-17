"""Offline evaluation boundary tests; no production LLM, DB or agent calls."""
from types import SimpleNamespace

from agent_test.final_advice_agent.comparison_audit import audit_comparison
from agent_test.supervisor.strict_observation import (
    SelectorObserver, call_observations, grade_template_calls, loaded_templates,
)


def statuses(rows):
    return {r['name']: r['status'] for r in rows}

def test_selector_observer_preserves_attempt_attributes():
    class Selector:
        attempts = 0
        usage = []
        model = 'test'

        def _request(self, data, instructions, schema, name):
            self.attempts += 1
            return {'route': 'template', 'selections': [], 'additional_work_quote': ''}

        def __call__(self, *args, **kwargs):
            return self._request({'question': 'q'}, '', {}, 'supervisor_primary')

    original = Selector()
    stages = []
    observed = SelectorObserver(original, original, stages)
    observed()
    assert observed.attempts == 1
    assert observed.model == 'test'
    assert stages[0]['api_attempted'] is True
    _, calls = call_observations(observed, stages, [{'status': 'returned'}], None, 0)
    assert calls['decision_api_attempts'] == calls['primary_decision_calls'] == 1
    assert calls['decision_invocations'] == 1
    assert calls['additional_decision_calls'] == 0


def sample():
    gold = {'template_sets': [['housing_cost_comparison', 'policy_search']],
            'decision_oracle': {'routes': ['template'], 'scenario': 'housing_cost_comparison',
                                'selection_sets': [['housing_cost_comparison', 'policy_search@rent']]},
            'call_oracle': {'decision_api_attempts': 2, 'primary_decision_calls': 1,
                            'additional_decision_calls': 1, 'planner_calls': 0}}
    primary = {'template_id': 'housing_cost_comparison', 'scenario_branch': ''}
    extra = {'template_id': 'policy_search', 'scenario_branch': 'rent'}
    actual = {'decision_stages': [
        {'name': 'supervisor_primary', 'status': 'returned', 'api_attempted': True,
         'response': {'route': 'template', 'selections': [primary]}},
        {'name': 'supervisor_additions', 'status': 'returned', 'api_attempted': True,
         'response': {'selections': [extra]}}],
        'decision_attempts': [{'status': 'returned'}],
        'decisions': [{'kind': 'template', 'selections': [primary, extra]}],
        'effective_template': 'housing_cost_comparison',
        'template_gate': {'template_id': 'housing_cost_comparison', 'decision': 'direct',
                          'execution_mode': 'locked_adaptive', 'scenario_template_id': 'housing_cost_comparison',
                          'continuity_template_ids': ['housing_cost_comparison', 'policy_search'],
                          'selected_branch_templates': [{'template_id': 'policy_search', 'scenario_id': 'rent'}]},
        'trace': [{'node': 'template_recipe_bound', 'output': {'template_ids': ['housing_cost_comparison', 'policy_search']}}]}
    calls = dict(gold['call_oracle'])
    return gold, actual, calls


def test_two_stage_selection_and_actual_load():
    gold, actual, calls = sample()
    checks, metrics = grade_template_calls(gold, actual, calls)
    assert all(c['status'] == 'pass' for c in checks)
    assert metrics['primary_decision_exact_match'] == metrics['additional_decision_exact_match'] == 1
    assert metrics['applied_template_exact_match'] == 1
    assert loaded_templates(actual)['selection_keys'] == ['housing_cost_comparison', 'policy_search@rent']


def test_connection_and_instruction_are_not_evaluated():
    gold, actual, calls = sample()
    baseline = grade_template_calls(gold, actual, calls)
    gold.update(required_agents=['contradiction'], allowed_agents=[], instruction_patterns={'fund': ['wrong']},
                plan_oracle={'branch_ids': ['wrong']}, requirements_oracle={'strict_required': True},
                semantic_checks=[{'id': 'bad', 'description': 'must not be called'}], max_profile_calls=0)
    actual['state_patch'] = {'execution_plan': {'tasks': [{'agent': 'wrong', 'objective': 'unrelated', 'depends_on': ['bad']}]}}
    calls['profile_calls'] = 99
    assert grade_template_calls(gold, actual, calls) == baseline


def test_raw_selection_without_runtime_load_fails():
    gold, actual, calls = sample()
    actual['trace'] = []
    checks, _ = grade_template_calls(gold, actual, calls)
    assert statuses(checks)['decision.merged'] == 'pass'
    assert statuses(checks)['template.loaded'] == 'fail'


def test_branch_selection_and_extra_api_calls_fail():
    gold, actual, calls = sample()
    actual['decision_stages'][1]['response']['selections'][0]['scenario_branch'] = 'jeonse'
    calls['decision_api_attempts'] = 3
    checks, _ = grade_template_calls(gold, actual, calls)
    assert statuses(checks)['decision.primary'] == 'pass'
    assert statuses(checks)['decision.additional'] == 'fail'
    assert statuses(checks)['calls.exact.decision_api_attempts'] == 'fail'


def test_direct_load_without_call_not_a_decision_accuracy_pass():
    gold = {'template_sets': [['savings_principal']], 'decision_oracle': {'scenario': 'PASS', 'selection_sets': [['savings_principal']]},
            'call_oracle': {'decision_api_attempts': 0, 'primary_decision_calls': 0, 'additional_decision_calls': 0, 'planner_calls': 0}}
    actual = {'effective_template': 'savings_principal', 'template_gate': {'template_id': 'savings_principal', 'decision': 'direct'},
              'trace': [], 'decision_attempts': [], 'decisions': [], 'decision_stages': []}
    checks, metrics = grade_template_calls(gold, actual, gold['call_oracle'])
    assert statuses(checks)['decision.primary'] == 'not_applicable'
    assert statuses(checks)['template.loaded'] == 'pass'
    assert 'primary_decision_exact_match' not in metrics


def test_one_call_scenario_without_option():
    gold, actual, calls = sample()
    gold['template_sets'] = [['housing_cost_comparison']]
    gold['decision_oracle']['selection_sets'] = [['housing_cost_comparison']]
    gold['call_oracle'].update(decision_api_attempts=1, additional_decision_calls=0)
    calls.update(decision_api_attempts=1, additional_decision_calls=0)
    actual['decision_stages'].pop()
    actual['decisions'][0]['selections'].pop()
    actual['template_gate']['continuity_template_ids'].pop()
    actual['template_gate']['selected_branch_templates'] = []
    actual['trace'][0]['output']['template_ids'].pop()
    checks, metrics = grade_template_calls(gold, actual, calls)
    assert all(c['status'] in {'pass', 'not_applicable'} for c in checks)
    assert metrics['second_stage_necessity_accuracy'] == 1
    assert 'additional_decision_exact_match' not in metrics


def test_direct_registered_scenario_identity():
    actual = {'effective_template': 'fixed_rate_comparison',
              'template_gate': {'template_id': 'fixed_rate_comparison', 'decision': 'direct'},
              'registered_scenario_templates': ['fixed_rate_comparison']}
    assert loaded_templates(actual)['scenario'] == 'fixed_rate_comparison'


def test_unknown_api_count_is_not_zero():
    _, counts = call_observations(None, [], [{'status': 'error'}], None, 0)
    assert counts['decision_api_attempts'] is None


def housing_case(*, mismatch=False, tie=False, partial=False):
    name = 'housing_total_cost_krw'
    tool = 'calculate_scoped_housing_cost'
    ids = ['rent', 'jeonse']
    scenarios = [{'id': sid, 'horizon_months': 12} for sid in ids]
    state = {'agent_results': {}}
    items, cells = {}, []
    for index, sid in enumerate(ids):
        ref = f'M{index+1:04d}'
        value = 100 if tie or index == 0 else 50
        p = {'source_task_id': sid, 'source_run_id': 'run_'+sid, 'scenario_id': sid,
             'name': name, 'value': value, 'unit': 'KRW', 'amount_basis': None,
             'as_of': '2026-12-17', 'value_kind': 'assumed', 'evidence_ref': 'e:'+sid}
        items[ref] = {'kind': 'M', 'payload': p}
        cells.append({'scenario_id': sid, 'metric': p})
        state['agent_results'][sid] = {'run_id': 'run_'+sid, 'data': {'calculation_evidence': {'e:'+sid: {
            'tool': tool, 'inputs': {'horizon_months': 12, 'available_cash_krw': 200 if mismatch and index else 100}}}}}
    row = {'name': name, 'tool': tool, 'unit': 'KRW', 'amount_basis': None, 'as_of': '2026-12-17',
           'value_kind': 'assumed', 'cells': cells,
           'differences': [{'from_scenario_id': 'rent', 'to_scenario_id': 'jeonse',
                            'value': cells[1]['metric']['value']-cells[0]['metric']['value'], 'unit': 'KRW',
                            'source_metrics': [c['metric'] for c in cells]}]}
    comparison = {'kind': 'scenario', 'status': 'comparable_metrics', 'rows': [row]}
    synth = {'coverage': 'partial' if partial else 'all_branch_outputs_present', 'native_contract': 'validated',
             'ranking_authorized': False, 'metric_assessments': [{'metric': name, 'unit': 'KRW', 'direction': 'lower',
                 'scenario_refs': [{'scenario_id': 'rent', 'ref': 'M0001'}, {'scenario_id': 'jeonse', 'ref': 'M0002'}],
                 'leading_scenario_ids': ids if tie else ['jeonse'], 'tied': tie, 'scope': 'metric_only'}]}
    return state, SimpleNamespace(items=items, scenarios=scenarios, blocked={}, omissions=[]), comparison, synth


def comparison_status(state, resolved, comparison, synth):
    checks, metrics = [], {}
    audit_comparison(state, resolved, comparison, synth, checks, metrics)
    return statuses(checks)


def test_housing_metric_basis_and_tie():
    for tie in (False, True):
        args = housing_case(tie=tie)
        assert set(comparison_status(*args).values()) == {'pass'}
    assert comparison_status(*housing_case(mismatch=True))['comparison.independent_basis'] == 'fail'


def test_independent_comparison_detects_silent_omission_and_wrong_difference():
    state, resolved, comparison, synth = housing_case()
    comparison['rows'][0]['differences'][0]['value'] = 99
    assert comparison_status(state, resolved, comparison, synth)['comparison.independent_basis'] == 'fail'
    comparison.update(rows=[], status='not_comparable')
    synth['metric_assessments'] = []
    assert comparison_status(state, resolved, comparison, synth)['comparison.independent_basis'] == 'fail'


def test_partial_and_wrong_leader_never_pass():
    state, resolved, comparison, synth = housing_case()
    synth['metric_assessments'][0]['leading_scenario_ids'] = ['rent']
    assert comparison_status(state, resolved, comparison, synth)['comparison.metric_only_leaders'] == 'fail'
    assert comparison_status(*housing_case(partial=True))['comparison.independent_basis'] == 'fail'
