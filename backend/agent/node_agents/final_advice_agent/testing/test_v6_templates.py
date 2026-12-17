"""V6 Final Advice contract regression: no live LLM, DB, or search required."""
from copy import deepcopy
from unittest import TestCase

from ..individual_advice.registry import REGISTRY, strategy_for
from ..individual_advice.evaluator import evaluate_stage
from ..llm.hierarchy_guidance import HIERARCHY_PROMPT
from ..scenario_synthesis.metrics import SCOPED_METRIC_LABELS, assess_metrics
from ..tools.comparison import comparison_input_fields, compare_if_needed
from ..tools.result_resolver import Resolved, _resolve_fund

DATE = '2026-12-17'
NEW = {
    'existing_contract_projection': ('contract', '환급액'),
    'loan_prepayment_calculation': ('liability', '순절감액'),
    'loan_capacity_calculation': ('liability', '이론 상한'),
    'asset_projection': ('calculation', '순자산'),
    'savings_plan_comparison': ('calculation', '납입원금'),
    'housing_cost_comparison': ('calculation', '보증금 원금'),
    'multi_contract_reallocation': ('contract', '순환급금'),
    'goal_debt_allocation': ('goal', '순포지션'),
    'goal_funding_comparison': ('goal', '순저축'),
}


def output(sid, tool, inputs, values, *, feasible=None, stamp=DATE, basis=None, note=None):
    """Construct a replay fixture in the existing Fund envelope, not real data."""
    tid = 'task_' + sid
    identity = {'task_id': tid, 'run_id': 'run_' + sid, 'plan_revision': 1, 'scenario_id': sid}
    alias = 'calc'
    ev = f"calc:{tid}:{identity['run_id']}:{alias}"
    result = dict(values)
    flags = {}
    if feasible is not None:
        flags['feasible'] = feasible
    if basis:
        flags['amount_basis'] = basis
    result.update(flags)
    if note:
        result['assumptions'] = [note]
    metrics = [{**identity, **flags, 'metric_id': f'{tid}:{alias}:{key}', 'name': key,
                'value': value, 'unit': 'KRW/month' if key.startswith('monthly_') else 'KRW',
                'as_of': stamp, 'value_kind': 'assumed', 'calculation_alias': alias,
                'evidence_ref': ev} for key, value in values.items()]
    return {**identity, 'status': 'completed', 'summary': 'test', 'evidence_refs': [ev], 'warnings': [],
            'needed_fields': [], 'data': {'result_schema_version': 'fund.v3', 'as_of': stamp, 'metrics': metrics,
            'calculations': [{'alias': alias, 'tool': tool, 'status': 'completed', 'data': result,
                              'evidence_ref': ev, 'provenance': []}],
            'calculation_evidence': {ev: {'result_alias': alias, 'tool': tool, 'inputs': inputs, 'provenance': []}},
            'series': [], 'goal_results': [], 'asset_snapshots': []}}


def resolve(*outputs, horizon=12):
    resolved = Resolved('비교해줘', {'operation': 'compare', 'analysis_mode': 'strategy_compare'},
                        [{'id': o['scenario_id'], 'label': o['scenario_id'], 'horizon_months': horizon} for o in outputs], None)
    for out in outputs:
        resolved.accepted[out['task_id']] = out
        _resolve_fund(resolved, out)
    return resolved


def compare(*outputs, horizon=12):
    r = resolve(*outputs, horizon=horizon)
    c = compare_if_needed(r)
    return r, c, assess_metrics(r, c)


def housing(sid, *, cash=30000000, amount=1200000, stamp=DATE, horizon=12, note=None):
    return output(sid, 'calculate_scoped_housing_cost', {'horizon_months': horizon, 'available_cash_krw': cash},
                  {'housing_total_cost_krw': amount, 'locked_own_deposit_krw': cash}, stamp=stamp, note=note)


CONTRACT_BASE = {'horizon_months': 12, 'available_cash_krw': 1000000, 'monthly_free_budget_krw': 500000,
                 'a_keep_value_krw': 3500000, 'a_net_refund_krw': 1000000, 'a_monthly_due_krw': 200000,
                 'b_keep_value_krw': 4800000, 'b_net_refund_krw': 1000000, 'b_monthly_due_krw': 300000}
DEBT_BASE = {'horizon_months': 12, 'target_amount_krw': 30000000, 'initial_goal_assets_krw': 1000000,
             'monthly_free_budget_krw': 1000000, 'loan_balance_krw': 10000000, 'loan_annual_rate_pct': '3',
             'loan_term_months': 24, 'loan_repayment_method': 'equal_payment', 'extra_repayment_fee_krw': 0,
             'extra_repayment_permission': 'allowed'}


class V6TemplateTests(TestCase):
    def test_registry_and_guidance(self):
        for tid, (group, phrase) in NEW.items():
            with self.subTest(tid=tid):
                self.assertIn(tid, REGISTRY)
                self.assertEqual(strategy_for(tid).id, group)
                self.assertIn(phrase, strategy_for(tid).guidance)
        self.assertEqual(len(REGISTRY), 54)
        self.assertEqual(strategy_for('unknown').id, 'neutral')
        self.assertEqual(strategy_for('contract_switch').id, 'contract')

    def test_registry_matches_supervisor(self):
        from agent.supervisor.planning.tasks.registry import REGISTRY as supervisor_registry
        self.assertEqual(set(REGISTRY), set(supervisor_registry))

    def test_housing_resolver_retains_new_common_basis(self):
        r, c, assessments = compare(housing('rent', amount=2400000), housing('jeonse', amount=1200000))
        self.assertEqual(r.items['M0001']['internal']['inputs']['available_cash_krw'], 30000000)
        self.assertNotIn('available_cash_krw', r.items['M0001']['context'])
        self.assertEqual(c['status'], 'comparable_metrics')
        self.assertEqual({row['name'] for row in c['rows']}, {'housing_total_cost_krw', 'locked_own_deposit_krw'})
        self.assertEqual([(a['metric'], a['leading_scenario_ids']) for a in assessments], [('housing_total_cost_krw', ['jeonse'])])

    def test_housing_different_cash_is_not_comparable(self):
        _, c, a = compare(housing('rent'), housing('jeonse', cash=20000000))
        self.assertEqual(c['status'], 'not_comparable')
        self.assertEqual(a, [])

    def test_housing_date_or_horizon_mismatch(self):
        for other in (housing('jeonse', stamp='2026-12-16'), housing('jeonse', horizon=24)):
            with self.subTest(other=other['data']['as_of']):
                _, c, a = compare(housing('rent'), other)
                self.assertEqual(c['status'], 'not_comparable')
                self.assertEqual(a, [])

    def test_missing_comparison_basis_not_recovered_from_other_branch(self):
        out = housing('jeonse')
        evidence = next(iter(out['data']['calculation_evidence'].values()))
        del evidence['inputs']['available_cash_krw']
        _, c, a = compare(housing('rent'), out)
        self.assertEqual(c['status'], 'not_comparable')
        self.assertFalse(a)

    def test_contract_reallocation_feasibility_and_shared_basis(self):
        a = output('a', 'calculate_scoped_reallocation', {**CONTRACT_BASE, 'a_action': 'keep'}, {'comparison_assets_krw': 1000}, feasible=True)
        b = output('b', 'calculate_scoped_reallocation', {**CONTRACT_BASE, 'a_action': 'terminate'}, {'comparison_assets_krw': 1200}, feasible=True)
        _, c, assessed = compare(a, b)
        self.assertEqual(c['status'], 'comparable_metrics')
        self.assertEqual(assessed[0]['leading_scenario_ids'], ['b'])
        self.assertEqual(assessed[0]['scope'], 'metric_only')
        for candidate in (output('b', 'calculate_scoped_reallocation', CONTRACT_BASE, {'comparison_assets_krw': 1200}, feasible=False),
                          output('b', 'calculate_scoped_reallocation', CONTRACT_BASE, {'comparison_assets_krw': 1200}),
                          output('b', 'calculate_scoped_reallocation', {**CONTRACT_BASE, 'a_net_refund_krw': 200}, {'comparison_assets_krw': 1200}, feasible=True)):
            _, c, assessed = compare(a, candidate)
            self.assertEqual(c['status'], 'not_comparable')
            self.assertFalse(assessed)

    def test_three_goal_debt_branches_keep_tradeoffs(self):
        outs = [output(sid, 'calculate_scoped_goal_debt', {**DEBT_BASE, 'savings_share_pct': share},
                       {'projected_goal_amount_krw': savings, 'remaining_debt_krw': debt, 'net_position_krw': savings-debt})
                for sid, share, savings, debt in [('save', 100, 1000, 600), ('balanced', 50, 900, 400), ('repay', 0, 800, 0)]]
        _, c, a = compare(*outs)
        self.assertEqual(c['status'], 'comparable_metrics')
        leaders = {row['metric']: row['leading_scenario_ids'] for row in a}
        self.assertEqual(leaders['projected_goal_amount_krw'], ['save'])
        self.assertEqual(leaders['remaining_debt_krw'], ['repay'])
        self.assertEqual(leaders['net_position_krw'], ['repay'])
        self.assertTrue(all(x['scope'] == 'metric_only' for x in a))
        outs[-1]['data']['calculation_evidence'][outs[-1]['evidence_refs'][0]]['inputs']['extra_repayment_fee_krw'] = 5
        self.assertEqual(compare(*outs)[1]['status'], 'not_comparable')

    def test_goal_funding_no_cross_tool_difference(self):
        a = output('self', 'calculate_goal_amount', {'months': 12, 'target_amount_krw': 1000, 'initial_goal_assets_krw': 0}, {'funding_gap_krw': 400})
        b = output('loan', 'calculate_scoped_goal_funding', {'horizon_months': 12}, {'funding_gap_krw': 400, 'hypothetical_loan_principal_krw': 400}, feasible=True)
        r, c, a = compare(a, b)
        self.assertEqual(len(r.items), 3)
        self.assertEqual(c['status'], 'not_comparable')
        self.assertFalse(a)

    def test_savings_conventions_must_match(self):
        base = {'term_months': 12, 'monthly_contribution_krw': 300000, 'contribution_timing': 'end',
                'interest_type': 'compound', 'compounds_per_year': 12, 'tax_rate_pct': 0}
        a = output('a', 'calculate_savings_maturity', base, {'gross_maturity_krw': 4000000}, basis='gross')
        b = output('b', 'calculate_savings_maturity', base.copy(), {'gross_maturity_krw': 4100000}, basis='gross')
        self.assertEqual(compare(a, b)[1]['status'], 'comparable_metrics')
        for field, value in [('term_months', 24), ('monthly_contribution_krw', 500000), ('compounds_per_year', 1), ('tax_rate_pct', 15.4), ('contribution_timing', 'beginning')]:
            altered = deepcopy(b)
            altered['data']['calculation_evidence'][altered['evidence_refs'][0]]['inputs'][field] = value
            self.assertEqual(compare(a, altered)[1]['status'], 'not_comparable', field)

    def test_invalid_metric_does_not_enter_comparison(self):
        out = housing('jeonse')
        out['data']['metrics'][0]['value'] = 42
        r, c, assessed = compare(housing('rent'), out)
        self.assertTrue(r.omissions)
        self.assertEqual(c['status'], 'not_comparable')
        self.assertFalse(assessed)

    def test_assumptions_retained_and_unsafe_note_not_exposed(self):
        r = resolve(housing('rent', note='보증금 전액 반환 가정.'), housing('jeonse', note='[[M0001]]'))
        self.assertIn('보증금 전액 반환 가정.', r.warnings)
        self.assertNotIn('[[M0001]]', r.warnings)

    def test_explicit_leaf_mapping_remains_independent(self):
        a, b = housing('rent'), housing('jeonse')
        r = resolve(a, b)
        tasks = [{'task_id': o['task_id'], 'scenario_id': o['scenario_id'], 'depends_on': []} for o in (a, b)]
        state = {'turn_id': 'turn', 'consultation_id': 'session', 'execution_plan': {'revision': 1, 'tasks': tasks},
                 'scenario_state': {'scenarios': r.scenarios}, 'workflow_report': {'template_gate': {'template_id': 'housing_cost_comparison'},
                 'advice_template_bindings': {'turn_id': 'turn', 'consultation_id': 'session', 'plan_revision': 1, 'bindings': [
                     {'scenario_id': 'rent', 'template_id': 'asset_projection', 'template_instance_id': 'a', 'task_ids': [a['task_id']]},
                     {'scenario_id': 'jeonse', 'template_id': 'housing_gap_calculation', 'template_instance_id': 'b', 'task_ids': [b['task_id']]}]}}}
        stage = {'stage_id': 'rent_stage', 'scenario_id': 'rent', 'task_ids': [a['task_id']], 'shared_task_ids': []}
        branch = evaluate_stage(state, r, stage)
        self.assertEqual(branch['evaluations'][0]['template_id'], 'asset_projection')
        self.assertEqual(branch['template_hints'], ['housing_cost_comparison'])
        self.assertTrue(all(r.items[k]['payload']['scenario_id'] == 'rent' for k in branch['evaluations'][0]['refs']))
        state['workflow_report']['advice_template_bindings']['turn_id'] = 'other'
        self.assertIsNone(evaluate_stage(state, r, stage)['evaluations'][0]['template_id'])

    def test_known_labels_and_historical_guidance(self):
        for key in ('housing_total_cost_krw', 'comparison_assets_krw', 'hypothetical_loan_principal_krw', 'affordable_principal_krw', 'refund_krw'):
            self.assertIn(key, SCOPED_METRIC_LABELS)
        self.assertIn('available_cash_krw', comparison_input_fields('calculate_scoped_housing_cost'))
        self.assertIn('compounds_per_year', comparison_input_fields('calculate_savings_maturity'))
        self.assertEqual(comparison_input_fields('unknown'), ())
        self.assertIn('과거 추천 참조', HIERARCHY_PROMPT)
        self.assertIn('feasible=false', HIERARCHY_PROMPT)
