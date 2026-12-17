"""Offline native scoped job contracts. No DB, network or model calls."""
from copy import deepcopy
import unittest

from agent.supervisor.planning.scoped_execution import source_key, registered_fields, requested_fields, STRATEGIES, SUPPORTED
from agent.supervisor.planning.scenarios.composition import validate_registry
from agent.supervisor.engine.execution.scoped_runtime import KEY, make_tasks, project_input, fund_calls, verify_fund_output, advice_bindings
from agent.supervisor.planning.tasks.commands import validate

CASES = {
    'savings_plan_comparison': ('저축안 A와 B 원금 비교', dict(a_monthly_contribution_krw=100000, a_term_months=12, b_monthly_contribution_krw=200000, b_term_months=24)),
    'housing_cost_comparison': ('월세 전세 비교', dict(horizon_months=24, available_cash_krw=30000000, rent_deposit_krw=5000000, monthly_rent_krw=400000, rent_fees_krw=100000, jeonse_deposit_krw=100000000, jeonse_fees_krw=200000, loan_annual_rate_pct=3)),
    'multi_contract_reallocation': ('두 계약 운용 비교', dict(horizon_months=12, available_cash_krw=1000000, monthly_free_budget_krw=500000, a_keep_value_krw=3500000, a_net_refund_krw=1000000, a_monthly_due_krw=200000, b_keep_value_krw=4800000, b_net_refund_krw=1000000, b_monthly_due_krw=300000, a_a_action='keep', a_b_action='terminate', b_a_action='terminate', b_b_action='keep')),
    'goal_debt_allocation': ('저축 목표와 부채 추가상환 배분 비교', dict(target_amount_krw=10000000, initial_goal_assets_krw=1000000, monthly_free_budget_krw=500000, horizon_months=24, loan_balance_krw=5000000, loan_annual_rate_pct=5, loan_term_months=24, loan_repayment_method='equal_payment', extra_repayment_fee_krw=0, extra_repayment_permission='allowed')),
    'goal_funding_comparison': ('지출 목표 자기자금과 부족분 대출 비교', dict(target_amount_krw=10000000, initial_goal_assets_krw=1000000, monthly_free_budget_krw=500000, horizon_months=12, loan_annual_rate_pct=3, loan_term_months=24, loan_repayment_method='equal_payment', loan_fees_krw=0, post_goal_monthly_budget_krw=500000)),
    'existing_contract_projection': ('해지 정산', dict(principal_krw=1000, confirmed_refund_krw=1200, fees_krw=0, clawback_krw=100)),
    'loan_prepayment_calculation': ('조기상환 이자 계산', dict(principal_krw=1000000, annual_rate_pct=5, term_months=24, repayment_method='equal_payment', rate_kind='fixed', prepayment_krw=200000, prepayment_fee_krw=0, after_term_months=12)),
    'loan_capacity_calculation': ('월 상환 예산 기준 대출 원금 역산', dict(monthly_payment_budget_krw=500000, annual_rate_pct=5, term_months=24, repayment_method='equal_payment', rate_kind='fixed', principal_limit_krw=10000000)),
    'asset_projection': ('자산 전망', dict(horizon_months=24,total_assets_krw=10000000,available_assets_krw=8000000,total_debt_krw=0,monthly_net_income_krw=2500000,monthly_living_expenses_krw=1500000,monthly_debt_payment_krw=0,existing_monthly_contribution_krw=200000,amount_basis='net',assume_other_assets_constant='true')),
}


def source(tid, values):
    return {'consultation_id':'scope-test', 'turn_id':'turn-test', 'consultation_context':{'facts':{
        source_key(tid,k): {'value':v,'source':'user_reported','quote':k+': '+str(v),'source_turn_id':'turn-test'} for k,v in values.items()}}}


def build(tid, q=None, vals=None):
    question, values = CASES[tid]
    s = source(tid, values if vals is None else vals)
    tasks, manifest, missing = make_tasks(tid, question if q is None else q, s)
    if missing:
        raise AssertionError(missing)
    s['consultation_context'][KEY] = manifest
    s['execution_plan']={'revision':1,'tasks':tasks}
    s['scenario_state']=manifest['scenario_state']
    return s,tasks


def input_for(s,t):
    return project_input(s,t,{**t, 'run_id':'run-test', 'plan_revision':1},canonical=lambda k:k)


class ScopedJobTests(unittest.TestCase):
    def test_all_nine_compile_and_dispatch(self):
        self.assertEqual(set(CASES), SUPPORTED)
        validate_registry()
        for tid in CASES:
            with self.subTest(tid=tid):
                s, tasks = build(tid)
                n = 3 if tid=='goal_debt_allocation' else 2 if tid in STRATEGIES else 1
                self.assertEqual(len(tasks),n)
                self.assertEqual(len({t['task_id'] for t in tasks}),n)
                validate(tasks, (s['scenario_state'] or {}).get('scenarios',[]))
                for t in tasks:
                    p=input_for(s,t); calls=fund_calls(p)
                    self.assertEqual(len(calls),1)
                    self.assertEqual(p['profile_view']['financial_profile'],{})
                binding=advice_bindings(s,s['execution_plan'])
                self.assertEqual(len(binding['bindings']), n)
                self.assertEqual({t['task_id'] for t in tasks}, {r['task_ids'][0] for r in binding['bindings']})

    def test_branches_do_not_leak(self):
        s,tasks=build('savings_plan_comparison')
        for t, amount, period in zip(tasks,(100000,200000),(12,24)):
            p=input_for(s,t); f=p['consultation_inputs']
            self.assertEqual(f['monthly_contribution_krw']['value'],amount)
            self.assertEqual(f['term_months']['value'],period)
            self.assertEqual(len(f[KEY]['body']['facts']),2)
            self.assertEqual(len(fund_calls(p)[0]['arguments']),2)

    def test_missing_does_not_publish(self):
        for tid,(q,values) in CASES.items():
            with self.subTest(tid=tid):
                key=next(k for k,f in requested_fields(tid,q) if f.required)
                s=source(tid, values);del s['consultation_context']['facts'][key]
                tasks,m,missing=make_tasks(tid,q,s)
                self.assertEqual(tasks,[]);self.assertIsNone(m);self.assertIn(key,missing)

    def test_tampered_scope_rejected(self):
        s,tasks=build('savings_plan_comparison')
        task={**tasks[0],'scenario_id':'plan_b'}
        with self.assertRaisesRegex(ValueError,'SCOPED_TASK_CONTRACT'):
            input_for(s,task)

    def test_stale_facts_rejected(self):
        s,tasks=build('savings_plan_comparison')
        s['consultation_context']['facts']['scoped_savecmp_a_monthly_contribution_krw']['value']=500000
        with self.assertRaisesRegex(ValueError,'SCOPED_STALE_FACT'):
            input_for(s,tasks[0])
        # Other branch can still be independently checked.
        self.assertEqual(fund_calls(input_for(s,tasks[1]))[0]['name'],'calculate_savings_principal')

    def test_wrong_manifest_rejected(self):
        s,tasks=build('housing_cost_comparison')
        s['consultation_id']='different'
        with self.assertRaisesRegex(ValueError,'SCOPED_MANIFEST_IDENTITY'):
            input_for(s,tasks[0])

    def test_fund_missing_manifest_fails_closed(self):
        s,tasks=build('housing_cost_comparison')
        p=input_for(s,tasks[0]);del p['consultation_inputs'][KEY]
        with self.assertRaisesRegex(ValueError,'SCOPED_MISSING_MANIFEST'):
            fund_calls(p)
        self.assertIsNone(fund_calls({'task_id':'ordinary','objective':'ordinary'}))

    def test_fund_evidence_bound_to_original(self):
        s,tasks=build('savings_plan_comparison');t=tasks[0]
        out={'data':{'calculations':[{'tool':'calculate_savings_principal','alias':'scoped_result','evidence_ref':'ref'}],
                     'calculation_evidence':{'ref':{'inputs':{'monthly_contribution_krw':100000,'term_months':12}}}}}
        self.assertEqual(verify_fund_output(s,t,out),[])
        bad=deepcopy(out);bad['data']['calculation_evidence']['ref']['inputs']['monthly_contribution_krw']=200000
        self.assertEqual(verify_fund_output(s,t,bad),['SCOPED_CALCULATION_INPUT_MISMATCH'])

    def test_explicit_net_rate_requires_tax(self):
        tid='savings_plan_comparison';q,values=CASES[tid]
        values={**values,'a_annual_rate_pct':3,'b_annual_rate_pct':4,'interest_method':'simple','contribution_timing':'end'}
        s=source(tid,values);tasks,_,missing=make_tasks(tid,'세후 만기 수령액 비교',s)
        self.assertFalse(tasks);self.assertIn(source_key(tid,'tax_rate_pct'),missing)
        values['tax_rate_pct']=15.4
        s,tasks=build(tid,'세후 만기 수령액 비교',values)
        self.assertEqual(fund_calls(input_for(s,tasks[0]))[0]['name'],'calculate_savings_maturity')

    def test_maturity_has_actual_tool(self):
        tid='existing_contract_projection'
        s,t=build(tid,'기존 예금 세후 만기 수령액',dict(maturity_principal_krw=1000000,maturity_term_months=12,maturity_annual_rate_pct=3,maturity_interest_method='simple',maturity_tax_rate_pct=15.4))
        p=input_for(s,t[0]);c=fund_calls(p)[0]
        self.assertEqual(c['name'],'calculate_deposit_maturity')
        self.assertEqual(c['arguments']['principal_krw']['ref'],'consultation.deposit_principal_krw.value')

    def test_no_custom_unverified_allocation(self):
        tid='goal_debt_allocation';_,values=CASES[tid]
        with self.assertRaisesRegex(ValueError,'CUSTOM_ALLOCATION'):
            make_tasks(tid,'저축 70% 배분 비교',source(tid,values))

    def test_profile_requirements_unique(self):
        from agent.supervisor.planning.tasks.registry import REGISTRY
        fields=[]
        for tid in SUPPORTED:
            names=[k for k,_ in registered_fields(tid)]
            fields.extend(names)
            self.assertEqual(set(names),{r.field for r in REGISTRY[tid].requirements})
        self.assertEqual(len(fields),len(set(fields)))
