"""Typed coverage recipes and safe promotion boundaries; no DB/LLM calls."""
import unittest

from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.planning.tasks.coverage import MODES, STRATEGY_CANDIDATES, validated_inputs
from agent.supervisor.planning.scenarios.registry import draft_only
from agent.supervisor.planning.adaptive import adapt_draft
from agent.supervisor.planning.tasks.catalog_view import EXAMPLES


def facts(**values):
    return {k: {'value': v} for k, v in values.items()}


class CoverageRuntimeTests(unittest.TestCase):
    def test_termination_with_explicit_zero_cost(self):
        tid = 'existing_contract_projection'
        q = '해지 정산금 계산'
        f = facts(principal_krw=1000, confirmed_refund_krw=1030, fees_krw=0, clawback_krw=0)
        d = compile_template(tid, q, f)
        p = adapt_draft(tid, d, f)
        self.assertEqual([t['agent'] for t in p.tasks], ['fund'])
        self.assertIn('calculate_early_termination', p.tasks[0]['objective'])
        self.assertNotIn('execution_blocker', d)

    def test_termination_missing_cost(self):
        tid = 'existing_contract_projection'
        f = facts(principal_krw=1000, confirmed_refund_krw=1030, fees_krw=0)
        self.assertIn('clawback_krw', compile_template(tid, '해지 정산', f)['execution_blocker'])

    def test_termination_conflicting_cost(self):
        f = facts(principal_krw=1000, confirmed_refund_krw=5, fees_krw=7, clawback_krw=0)
        with self.assertRaisesRegex(ValueError, 'SETTLEMENT_BASIS_CONFLICT'):
            validated_inputs('existing_contract_projection', f)

    def test_prepayment_typed(self):
        f = facts(principal_krw=1000, annual_rate_pct=5, term_months=24, repayment_method='원리금균등', rate_kind='고정금리', prepayment_krw=100, prepayment_fee_krw=0, after_term_months=24)
        d = compile_template('loan_prepayment_calculation', '조기상환 이자 절감액 계산', f)
        self.assertEqual(d['coverage_mode'], 'calculate_early_repayment')
        self.assertEqual(len(d['execution_plan']['tasks']), 1)
        f['prepayment_krw']['value'] = 1001
        self.assertIn('PREPAYMENT_BOUNDS', compile_template('loan_prepayment_calculation', '조기상환 이자 절감액 계산', f)['execution_blocker'])

    def test_capacity_requires_explicit_limit(self):
        f = facts(monthly_payment_budget_krw=500000, annual_rate_pct=5, term_months=24, repayment_method='equal_payment', rate_kind='fixed')
        self.assertIn('principal_limit_krw', compile_template('loan_capacity_calculation', '상환 예산으로 원금 역산', f)['execution_blocker'])
        f['principal_limit_krw'] = {'value': 30000000}
        self.assertEqual(compile_template('loan_capacity_calculation', '상환 예산으로 원금 역산', f)['coverage_mode'], 'solve_loan_capacity')

    def test_asset_scope_no_unsupported_debt(self):
        f = facts(horizon_months=24, total_assets_krw=10000000, available_assets_krw=8000000, total_debt_krw=0,
                  monthly_net_income_krw=2500000, monthly_living_expenses_krw=1500000, monthly_debt_payment_krw=0,
                  existing_monthly_contribution_krw=200000, amount_basis='net', assume_other_assets_constant=True)
        tid = 'asset_projection'
        self.assertEqual(compile_template(tid, '앞으로 2년 후 순자산 전망', f)['coverage_mode'], 'project_future_assets')
        f['total_debt_krw']['value'] = 500000
        self.assertIn('ASSET_SCOPE_UNSUPPORTED', compile_template(tid, '앞으로 2년 후 순자산 전망', f)['execution_blocker'])

    def test_candidates_require_scoped_publication(self):
        for tid in STRATEGY_CANDIDATES:
            with self.subTest(tid=tid):
                self.assertFalse(draft_only(tid))
                d = compile_template(tid, EXAMPLES[tid], {})
                self.assertIn('execution_blocker', d)
                with self.assertRaises(ValueError):
                    adapt_draft(tid, d, {})

    def test_new_fields_covered_by_registry(self):
        from agent.supervisor.planning.tasks.registry import REGISTRY
        from agent.supervisor.planning.scoped_execution import registered_fields
        for tid in MODES:
            self.assertEqual({r.field for r in REGISTRY[tid].requirements}, {k for k, _ in registered_fields(tid)})
            self.assertIn(tid, EXAMPLES)

    def test_unsupported_modes_do_not_fabricate_output(self):
        for tid, q in [('existing_contract_projection', '만기까지 유지하면 얼마야?'), ('loan_prepayment_calculation', '잔액만 계산'), ('asset_projection', '신규 대출과 투자 수익률 전망')]:
            self.assertEqual(compile_template(tid, q, {})['execution_plan']['tasks'], [])


class GoalAndDepositVariantsTests(unittest.TestCase):
    def test_period_requires_contribution_and_bound(self):
        from agent.supervisor.context.requirements import requirements
        question='매달 70만원씩 모으면 3천만원까지 얼마나 걸려?'
        fields={r.field for r in requirements('financial_goal',question) if r.required}
        self.assertEqual(fields,{'target_amount_krw','initial_savings_krw','monthly_contribution_krw','max_months'})
        f=facts(target_amount_krw=30000000,initial_savings_krw=0,monthly_contribution_krw=700000,max_months=120)
        d=compile_template('financial_goal',question,f)
        objective=d['execution_plan']['tasks'][0]['objective']
        self.assertIn('목표 달성 필요 기간',objective)
        self.assertNotIn('solve_goal_period',objective)
        self.assertEqual(d['execution_plan']['tasks'][0]['agent'],'fund')

    def test_feasibility_retains_monthly_amount(self):
        f=facts(target_amount_krw=30000000,initial_savings_krw=0,monthly_contribution_krw=800000,horizon_months=36)
        d=compile_template('financial_goal','월 80만원으로 3년 안에 가능한가?',f)
        objective=d['execution_plan']['tasks'][0]['objective']
        self.assertIn('목표 달성 여부와 부족액',objective)
        self.assertNotIn('calculate_goal_amount',objective)
        self.assertIn('800000',d['execution_plan']['tasks'][0]['objective'])

    def test_interest_requires_verified_binding(self):
        d=compile_template('financial_goal','이자까지 포함하면 월 얼마를 넣어야 해?',{})
        self.assertEqual(d['execution_blocker'],'GOAL_INTEREST_INPUT_CONTRACT_NOT_VERIFIED')

    def test_committed_deposit_no_assumed_reserve(self):
        from agent.supervisor.context.requirements import requirements
        q='1000만원을 정기예금에 넣고 싶어. 12개월 추천해줘.'
        self.assertEqual({r.field for r in requirements('deposit_allocation',q) if r.required},{'deposit_principal_krw','term_months'})
        d=compile_template('deposit_allocation',q,facts(deposit_principal_krw=10000000,term_months=12))
        self.assertNotIn('None원',d['execution_plan']['tasks'][1]['objective'])
        self.assertIn('미확인',d['execution_plan']['tasks'][1]['objective'])
