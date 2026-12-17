"""Composite fund totals must be calculated from observed tool results."""
import unittest

from agent_test.fund_agent.evaluator import derived_value_checks, tool_call_count_check


class FundDerivedValueTests(unittest.TestCase):
    def setUp(self):
        self.calculations = [
            {'tool': 'calculate_savings_maturity', 'status': 'completed', 'data': {'principal_krw': 7200000, 'gross_maturity_krw': 7515000}},
            {'tool': 'calculate_deposit_maturity', 'status': 'completed', 'data': {'principal_krw': 3644850, 'gross_maturity_krw': 3798298}},
            {'tool': 'calculate_savings_maturity', 'status': 'completed', 'data': {'principal_krw': 3600000, 'gross_maturity_krw': 3717000}},
        ]
        self.rule = {'name': 'difference_switch_minus_keep_krw', 'equals': 298,
                     'terms': [
                         {'tool': 'calculate_deposit_maturity', 'principal_krw': 3644850, 'path': 'gross_maturity_krw', 'sign': 1},
                         {'tool': 'calculate_savings_maturity', 'principal_krw': 3600000, 'path': 'gross_maturity_krw', 'sign': 1},
                         {'tool': 'calculate_savings_maturity', 'principal_krw': 7200000, 'path': 'gross_maturity_krw', 'sign': -1},
                     ]}

    def test_derived_difference_uses_observed_components(self):
        result = derived_value_checks(self.calculations, [self.rule])[0]
        self.assertEqual(result['status'], 'pass')
        self.assertEqual(result['actual'], {'expected': 298, 'actual': [298]})
        self.calculations[2]['data']['gross_maturity_krw'] += 1
        self.assertEqual(derived_value_checks(self.calculations, [self.rule])[0]['status'], 'fail')

    def test_missing_or_ambiguous_component_fails(self):
        self.assertEqual(derived_value_checks(self.calculations[:2], [self.rule])[0]['status'], 'fail')
        self.assertEqual(derived_value_checks(self.calculations + [self.calculations[2]], [self.rule])[0]['status'], 'fail')


class FundToolCallCountTests(unittest.TestCase):
    savings = {'tool': 'calculate_savings_maturity', 'status': 'completed', 'data': {}}

    def test_extra_call_of_same_tool_fails(self):
        reference = [{'name': 'calculate_savings_maturity'}]
        self.assertEqual(tool_call_count_check([self.savings], reference)['status'], 'pass')
        result = tool_call_count_check([self.savings] * 3, reference)
        self.assertEqual(result['status'], 'fail')
        self.assertTrue(result['critical'])
        self.assertEqual(result['actual'], {'calculate_savings_maturity': {'allowed': 1, 'actual': 3}})

    def test_counts_per_tool_and_allows_fewer_calls(self):
        reference = [{'name': 'calculate_goal_amount'}, {'name': 'calculate_savings_principal'}]
        goal = {'tool': 'calculate_goal_amount', 'status': 'completed', 'data': {}}
        self.assertEqual(tool_call_count_check([goal], reference)['status'], 'pass')
        self.assertEqual(tool_call_count_check([goal, goal], reference)['status'], 'fail')

    def test_tools_outside_reference_are_left_to_allowed_tools(self):
        reference = [{'name': 'calculate_savings_maturity'}]
        principal = {'tool': 'calculate_savings_principal', 'status': 'completed', 'data': {}}
        result = tool_call_count_check([principal, self.savings], reference)
        self.assertEqual(result['status'], 'pass')
        self.assertEqual(result['actual'], {'calculate_savings_maturity': {'allowed': 1, 'actual': 1}})

    def test_repeated_reference_tool_allows_that_many(self):
        reference = [{'name': 'calculate_savings_maturity'}] * 2
        self.assertEqual(tool_call_count_check([self.savings] * 2, reference)['status'], 'pass')
        self.assertEqual(tool_call_count_check([self.savings] * 3, reference)['status'], 'fail')


if __name__ == '__main__':
    unittest.main()
