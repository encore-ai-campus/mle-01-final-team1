"""Fund schema and numerical checks for the authority expansion; no DB/LLM."""
import unittest
from pydantic import ValidationError
from agent.node_agents.fund_agent.runtime.core import Blocked
from agent.node_agents.fund_agent.tools.scoped_finance import (
    calculate_scoped_goal_debt, calculate_scoped_goal_funding, calculate_scoped_housing_cost,
)


class ScopedToolMathTests(unittest.TestCase):
    def test_no_gap_ignores_unused_loan_terms(self):
        args = dict(target_amount_krw=1000000, initial_goal_assets_krw=1000000,
                    monthly_free_budget_krw=100000, horizon_months=12)
        out = calculate_scoped_goal_funding(args)
        self.assertEqual(out['funding_gap_krw'], 0)
        self.assertEqual(out['loan_total_cost_krw'], 0)
        self.assertEqual(out['hypothetical_loan_principal_krw'], 0)
        self.assertTrue(out['feasible'])
        self.assertEqual(out, calculate_scoped_goal_funding({**args, 'loan_fees_krw': 70000}))

    def test_positive_gap_requires_explicit_terms(self):
        args = dict(target_amount_krw=2000000, initial_goal_assets_krw=1000000,
                    monthly_free_budget_krw=0, horizon_months=12)
        with self.assertRaises(Blocked) as error:
            calculate_scoped_goal_funding(args)
        self.assertIn('loan_annual_rate_pct', error.exception.fields)
        out = calculate_scoped_goal_funding({**args, 'loan_annual_rate_pct': 0,
              'loan_term_months': 10, 'loan_repayment_method': 'equal_payment',
              'loan_fees_krw': 0, 'post_goal_monthly_budget_krw': 100000})
        self.assertEqual(out['funding_gap_krw'], 1000000)
        self.assertEqual(out['monthly_max_loan_payment_krw'], 100000)
        self.assertEqual(out['loan_total_cost_krw'], 0)
        self.assertTrue(out['feasible'])

    def test_verified_custom_share_preserves_budget(self):
        args = dict(target_amount_krw=1000000, initial_goal_assets_krw=0,
                    monthly_free_budget_krw=100000, horizon_months=1,
                    loan_balance_krw=1000000, loan_annual_rate_pct=0, loan_term_months=10,
                    loan_repayment_method='equal_payment', extra_repayment_fee_krw=0,
                    extra_repayment_permission='allowed')
        for share in (0, 1, 50, 70, 99, 100):
            out = calculate_scoped_goal_debt({**args, 'savings_share_pct': share})
            self.assertEqual(out['projected_goal_amount_krw'], 1000*share)
            self.assertEqual(out['remaining_debt_krw'], 900000-(100-share)*1000)
            self.assertEqual(out['net_position_krw'], -800000)
        for share in (-1, 101, 70.5, True, '70'):
            with self.assertRaises(ValidationError):
                calculate_scoped_goal_debt({**args, 'savings_share_pct': share})

    def test_housing_cost_no_loan(self):
        result = calculate_scoped_housing_cost(dict(horizon_months=12,
            available_cash_krw=11000000, deposit_krw=10000000, monthly_rent_krw=0,
            fees_krw=100000, loan_annual_rate_pct=0, housing_kind='jeonse'))
        self.assertEqual(result['loan_principal_krw'], 0)
        self.assertEqual(result['housing_total_cost_krw'], 100000)
        self.assertEqual(result['remaining_cash_krw'], 900000)
