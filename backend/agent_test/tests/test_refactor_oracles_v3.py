"""Pure evaluation regressions. No API, DB, model or production agent invocation."""
from copy import deepcopy
import unittest

from agent_test.common.diagnostics import diagnostic_status, error_details
from agent_test.common.judge_evidence import validate_evidence
from agent_test.common.mode_policy import independent_agents, resolve_mode
from agent_test.common.options import NotSupported
from agent_test.common.e2e_safety import require_verified_test_server
from agent_test.supervisor.mock_services import MockPreparation
from agent_test.supervisor.observations import decision_status, judge_view
from agent_test.supervisor.scenario_gold_checks import grade

STRATEGIES = {'contract_switch', 'fixed_rate_comparison'}


def spec(template='contract_switch'):
    return {'routes': ['plan_validator', 'ask_user'], 'template_sets': [[template, 'product_facts_lookup']],
            'decision_oracle': {'routes': ['template'], 'scenario': template, 'selection_sets': [[template, 'product_facts_lookup@keep']]},
            'plan_oracle': {'publish_policy': 'native_validated', 'branch_ids': ['keep', 'switch'], 'required_branch_roles': {'keep': ['fund'], 'switch': ['fund', 'product:savings']}, 'forbid_cross_branch_dependencies': True, 'options_must_be_scoped': True,
                            'options': [{'template_id': 'product_facts_lookup', 'branch_id': 'keep', 'target': 'synthetic product', 'fact_fields': ['rate_options']}]},
            'requirements_oracle': {'alternatives': [{'required': [], 'optional': [], 'conditional': []}], 'strict_required': True}}


def observation():
    route = {'kind': 'template', 'selections': [{'template_id': 'contract_switch', 'scenario_branch': ''}, {'template_id': 'product_facts_lookup', 'scenario_branch': 'keep'}]}
    tasks = [{'task_id': 'kf', 'agent': 'fund', 'scenario_id': 'keep', 'depends_on': []}, {'task_id': 'sp', 'agent': 'product', 'scenario_id': 'switch', 'depends_on': [], 'search_spec': {'mode': 'recommendations', 'product_types': ['savings']}}, {'task_id': 'sf', 'agent': 'fund', 'scenario_id': 'switch', 'depends_on': ['sp']}, {'task_id': 'scenario_extra_keep_product_facts_lookup_x', 'agent': 'product', 'scenario_id': 'keep', 'depends_on': [], 'search_spec': {'mode': 'facts', 'targets': [{'name': 'synthetic product'}], 'fact_fields': ['rate_options']}}]
    return {'decisions': [route], 'decision_attempts': [{'status': 'returned'}], 'effective_template': 'contract_switch', 'applied_template_ids': ['contract_switch', 'product_facts_lookup'], 'composed_requests': [{'route': route, 'template_ids': ['contract_switch', 'product_facts_lookup'], 'scenario_template': 'contract_switch', 'request': {'required_information': [], 'optional_information': [], 'conditional_information': []}}], 'next_node': 'plan_validator', 'state_patch': {'execution_plan': {'tasks': tasks}, 'scenario_state': {'scenarios': [{'id': 'keep'}, {'id': 'switch'}]}}}


def checks(expected, actual):
    rows, metrics = grade(expected, actual, strategy_ids=STRATEGIES)
    return {r['name']: r for r in rows}, metrics


class OracleV3Tests(unittest.TestCase):
    def test_valid_scenario_and_all_oracles(self):
        rows, metrics = checks(spec(), observation())
        self.assertTrue(rows)
        self.assertTrue(all(c['status'] == 'pass' for c in rows.values()), rows)
        self.assertEqual(metrics['decision_observed_exact_match'], 1)
        self.assertEqual(metrics['oracle_options_match'], 1)

    def test_wrong_branch_detected_even_with_same_template_set(self):
        actual = observation()
        actual['decisions'][0]['selections'][1]['scenario_branch'] = 'switch'
        actual['state_patch']['execution_plan']['tasks'][-1]['scenario_id'] = 'switch'
        rows, metrics = checks(spec(), actual)
        self.assertEqual(rows['oracle.initial_decision']['status'], 'fail')
        self.assertEqual(rows['oracle.published_options']['status'], 'fail')
        self.assertEqual(metrics['applied_template_exact_match'], 1)

    def test_decision_correct_but_applied_wrong(self):
        actual = observation()
        actual['effective_template'] = 'general'
        actual['applied_template_ids'] = ['general']
        rows, _ = checks(spec(), actual)
        self.assertEqual(rows['oracle.initial_decision']['status'], 'pass')
        self.assertEqual(rows['oracle.applied_templates']['status'], 'fail')

    def test_failed_contract_not_normal_mismatch(self):
        actual = observation()
        actual['decisions'] = []
        actual['decision_attempts'] = [{'status': 'error', 'error_type': 'ContractError', 'contract_code': 'SCENARIO_OPTION_NOT_ALLOWED'}]
        rows, metrics = checks(spec(), actual)
        self.assertEqual(decision_status(actual), 'contract_error')
        self.assertNotIn('decision_observed_exact_match', metrics)
        self.assertEqual(metrics['decision_attempt_exact_match'], 0)
        self.assertEqual(rows['oracle.decision_contract']['status'], 'fail')

    def test_historical_contract_error(self):
        actual = {'decisions': [], 'execution_budget': {'events': [{'name': 'llm.decision'}]}, 'trace': [{'data': {'code': 'SEMANTIC_SELECTION_FAILED', 'error_type': 'ContractError'}}]}
        rows, metrics = checks(spec(), actual)
        self.assertEqual(rows['oracle.decision_contract']['status'], 'fail')
        self.assertEqual(metrics['decision_attempt_exact_match'], 0)

    def test_no_call_vs_missing_observation(self):
        actual = {'decisions': [], 'decision_attempts': [], 'execution_budget': {'events': []}}
        rows, metrics = checks(spec(), actual)
        self.assertEqual(rows['oracle.initial_decision']['status'], 'not_applicable')
        self.assertNotIn('decision_attempt_exact_match', metrics)
        rows, _ = checks(spec(), {'decisions': []})
        self.assertEqual(rows['oracle.initial_decision']['status'], 'review')

    def test_cross_branch_dependency(self):
        actual = observation()
        actual['state_patch']['execution_plan']['tasks'][0]['depends_on'] = ['sp']
        rows, _ = checks(spec(), actual)
        self.assertEqual(rows['oracle.cross_branch_dependencies']['status'], 'fail')

    def test_option_cannot_feed_core(self):
        actual = observation()
        actual['state_patch']['execution_plan']['tasks'][0]['depends_on'] = [actual['state_patch']['execution_plan']['tasks'][-1]['task_id']]
        rows, _ = checks(spec(), actual)
        self.assertEqual(rows['oracle.published_options']['status'], 'fail')

    def test_same_branch_count_wrong_ids(self):
        actual = observation()
        actual['state_patch']['scenario_state']['scenarios'][1]['id'] = 'unexpected'
        rows, _ = checks(spec(), actual)
        self.assertEqual(rows['oracle.published_branch_layout']['status'], 'fail')

    def test_valid_wait_not_published_plan_failure(self):
        actual = observation()
        actual['next_node'] = 'ask_user'
        actual['state_patch'] = {'phase': 'waiting_for_user', 'pending_input': [{'status': 'pending', 'fields': ['amount'], 'question': 'amount?'}]}
        actual.pop('applied_template_ids')
        rows, _ = checks(spec(), actual)
        self.assertEqual(rows['oracle.valid_wait']['status'], 'pass')
        self.assertEqual(rows['oracle.published_branch_layout']['status'], 'not_applicable')
        self.assertEqual(rows['oracle.applied_templates']['status'], 'not_applicable')

    def test_required_is_not_pending(self):
        actual = observation()
        expected = spec()
        expected['required_question_fields'] = ['monthly_contribution_krw']
        expected['forbidden_question_fields'] = ['term_months']
        requirements = [{'scope': 'template:saving_recommendation', 'field': 'monthly_contribution_krw'}, {'scope': 'template:saving_recommendation', 'field': 'term_months'}]
        expected['requirements_oracle']['alternatives'][0]['required'] = requirements
        actual['composed_requests'][0]['request']['required_information'] = deepcopy(requirements)
        actual['state_patch']['pending_input'] = [{'status': 'pending', 'fields': ['monthly_contribution_krw']}]
        rows, _ = checks(expected, actual)
        self.assertEqual(rows['oracle.required_information']['status'], 'pass')
        self.assertEqual(rows['oracle.pending_input']['status'], 'pass')
        actual['state_patch']['pending_input'][0]['fields'].append('term_months')
        rows, _ = checks(expected, actual)
        self.assertEqual(rows['oracle.pending_input']['status'], 'fail')

    def test_required_scope_collision(self):
        actual = observation()
        expected = spec()
        expected['requirements_oracle']['alternatives'][0]['required'] = [{'scope': 'template:deposit_allocation', 'field': 'term_months'}]
        actual['composed_requests'][0]['request']['required_information'] = [{'scope': 'template:saving_recommendation', 'field': 'term_months'}]
        rows, _ = checks(expected, actual)
        self.assertEqual(rows['oracle.required_information']['status'], 'fail')

    def test_guidance_only_cannot_publish_two_branches(self):
        expected = spec()
        expected['plan_oracle']['publish_policy'] = 'guidance_only'
        rows, _ = checks(expected, observation())
        self.assertEqual(rows['oracle.publish_policy']['status'], 'fail')

    def test_no_plan_cannot_publish(self):
        expected = spec()
        expected['plan_oracle']['publish_policy'] = 'no_plan'
        rows, _ = checks(expected, observation())
        self.assertEqual(rows['oracle.publish_policy']['status'], 'fail')

    def test_fund_branch_evidence_does_not_mix_rates(self):
        actual = observation()
        expected = spec()
        expected['plan_oracle']['fund_evidence'] = [{'branch_id': 'keep', 'patterns': [['3\\.2%']]}, {'branch_id': 'switch', 'patterns': [['4\\.1%']]}]
        actual['state_patch']['execution_plan']['tasks'][0]['objective'] = '3.2% and 4.1%'
        actual['state_patch']['execution_plan']['tasks'][2]['objective'] = '4.1%'
        rows, _ = checks(expected, actual)
        self.assertEqual(rows['oracle.fund_evidence:keep']['status'], 'fail')
        self.assertEqual(rows['oracle.fund_evidence:switch']['status'], 'pass')

    def test_oracle_does_not_mutate_inputs(self):
        expected, actual = spec(), observation()
        saved = deepcopy((expected, actual))
        checks(expected, actual)
        self.assertEqual((expected, actual), saved)


class BoundaryTests(unittest.TestCase):
    def test_mock_is_input_only_and_zero_is_available(self):
        mock = MockPreparation({})
        req = {'is_temporary': True, 'current_profile': {'financial_profile': {'monthly_debt_payment_krw': 0}}, 'required_fields': ['financial_profile.monthly_debt_payment_krw', 'financial_profile.monthly_net_income_krw']}
        out = mock(req)
        self.assertEqual(out['field_status']['financial_profile.monthly_debt_payment_krw'], 'available')
        self.assertEqual(out['field_status']['financial_profile.monthly_net_income_krw'], 'not_loaded')
        self.assertTrue(mock.unsupported)
        self.assertEqual(out['changes'], [])

    def test_mode_policy(self):
        self.assertEqual(resolve_mode('financial_product_agent', 'auto'), 'live')
        self.assertEqual(resolve_mode('policy_agent', 'auto'), 'live')
        self.assertEqual(resolve_mode('profile_agent', 'auto'), 'fixture')
        self.assertEqual(resolve_mode('fund_agent', 'fixture'), 'fixture')
        self.assertNotIn('e2e', independent_agents())
        self.assertEqual(resolve_mode('reflection_agent', 'auto'), 'live')
        self.assertIn('reflection_agent', independent_agents())
        self.assertEqual(len(independent_agents()), 7)

    def test_e2e_unverified_blocked(self):
        with self.assertRaises(NotSupported):
            require_verified_test_server()

    def test_contract_code_only(self):
        class ContractError(ValueError):
            pass
        self.assertEqual(error_details(ContractError('SCENARIO_OPTION_NOT_ALLOWED'))['contract_code'], 'SCENARIO_OPTION_NOT_ALLOWED')
        self.assertNotIn('contract_code', error_details(ValueError('PRIVATE_SECRET')))

    def test_diagnostic_separate_from_gold_approval(self):
        row = {'status': 'review_required', 'score': 90, 'checks': [{'name': 'x', 'status': 'fail', 'critical': True}]}
        self.assertEqual(diagnostic_status(row, {'pass_threshold': 80}), 'failed')

    def test_judge_view_omits_draft(self):
        actual = observation()
        actual['next_node'] = 'ask_user'
        view = judge_view(actual, {'memory_calls': 0})
        self.assertIsNone(view['published_plan'])
        self.assertEqual(view['calls']['memory_calls'], 0)
        self.assertNotIn('decisions', view)


class EvidenceTests(unittest.TestCase):
    def test_typed_empty_and_zero_and_quote(self):
        actual = {'calls': {'memory': 0}, 'rows': [], 'message': '조건 "18개월" 유지', 'flag': False}
        refs = [{'path': '/calls/memory', 'kind': 'value', 'value_json': '0'}, {'path': '/rows', 'kind': 'value', 'value_json': '[]'}, {'path': '/message', 'kind': 'quote', 'value_json': '"18개월"'}]
        self.assertTrue(validate_evidence(actual, refs))
        self.assertFalse(validate_evidence(actual, [{'path': '/flag', 'kind': 'value', 'value_json': '0'}]))

    def test_wrong_path_and_paraphrase_rejected(self):
        actual = {'answer': '금리 확인', 'other': '만기 확인'}
        self.assertFalse(validate_evidence(actual, [{'path': '/other', 'kind': 'quote', 'value_json': '"금리 확인"'}]))
        self.assertFalse(validate_evidence(actual, [{'path': '/answer', 'kind': 'quote', 'value_json': '"금리를 확인했습니다"'}]))
        self.assertFalse(validate_evidence(actual, []))

    def test_escaped_pointer_absence_and_blocked_root(self):
        actual = {'a/b': {'~k': []}, 'input': 'copied question'}
        self.assertTrue(validate_evidence(actual, [{'path': '/a~1b/~0k', 'kind': 'value', 'value_json': '[]'}]))
        self.assertTrue(validate_evidence(actual, [{'path': '/a~1b', 'kind': 'absent', 'value_json': '"unknown"'}]))
        self.assertFalse(validate_evidence(actual, [{'path': '/input', 'kind': 'quote', 'value_json': '"copied question"'}], blocked_roots=('/input',)))


if __name__ == '__main__':
    unittest.main()
