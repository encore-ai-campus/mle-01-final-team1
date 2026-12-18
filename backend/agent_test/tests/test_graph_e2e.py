"""Offline tests of the new E2E oracle; never call the live graph or an API."""
from copy import deepcopy
import unittest

from agent_test.common.schema import load_cases
from agent_test.e2e.graph_checks import grade_turn, validate_case


def fixture():
    task = {'task_id': 'fund_1', 'agent': 'fund', 'run_id': 'run_1', 'scenario_id': None, 'status': 'completed', 'depends_on': []}
    identity = {'task_id': 'fund_1', 'run_id': 'run_1', 'scenario_id': None, 'plan_revision': 1}
    out = {**identity, 'status': 'completed', 'data': {'metrics': [{'name': 'principal_krw', 'value': 600000, 'unit': 'KRW'}]}}
    state = {'consultation_id': 'c1', 'turn_id': 't1', 'phase': 'completed', 'execution_plan': {'revision': 1, 'tasks': [task]},
             'agent_results': {'fund_1': out}, 'review_results': {'fund_1': {'target_run_id': 'run_1', 'acceptance': {'status': 'passed'}}},
             'agent_outbox': [], 'final_advice': {'validation': 'passed', 'advice_id': 'a1'}, 'advice_draft': None,
             'workflow_report': {'status': 'completed', 'stages': [{'stage': k} for k in ('entry', 'input_guardrail', 'supervisor', 'plan_validator', 'dispatcher', 'collector', 'final_advice', 'output_guard', 'renderer', 'output_guardrail')],
                                 'guardrails': {'input': {'status': 'pass', 'mode': 'placeholder'}, 'output': {'status': 'pass', 'mode': 'placeholder'}},
                                 'advice_binding_status': {'status': 'unbound', 'source': 'not_provided'},
                                 'output_guard': {'status': 'passed'}, 'composition': {'accepted_task_ids': ['fund_1']}, 'response': {'answer': '60만원', 'advice_id': 'a1', 'sections': [{'metrics': [{**out['data']['metrics'][0], 'source_task_id': 'fund_1', 'source_run_id': 'run_1', 'plan_revision': 1, 'scenario_id': None}]}]}, 'advice_attempts': 1}}
    return {'state': state, 'invocations': [{'agent': 'fund', 'input': {**identity, 'profile_view': {}}, 'output': deepcopy(out)}],
            'profile_wires': [], 'planner_observations': [], 'budget': {'llm_calls': 1, 'max_llm_calls': 18, 'events': [], 'llm_calls_by_role': {'fund': 1}, 'task_costs': {'run_1': {'llm_calls': 1, 'elapsed_ms': 10}}}}


RULE = {'statuses': ['completed'], 'required_agents': ['fund'], 'allowed_agents': ['fund'], 'accepted_agents': ['fund'],
        'profile_calls': [0], 'metrics': [{'name': 'principal_krw', 'value': 600000, 'unit': 'KRW', 'scenario_id': None}]}


def failures(turn, rule=RULE):
    return {c['name'] for c in grade_turn(turn, rule) if c['status'] == 'fail'}


class GraphE2EOracleTests(unittest.TestCase):
    def test_gold_schema_and_core_cases(self):
        cases = [c for c in load_cases('e2e') if c['kind'] == 'graph_e2e']
        self.assertTrue(cases)
        for c in cases:
            with self.subTest(case=c['case_id']):
                validate_case(c)
                self.assertEqual(c['modes'], ['live'])
                self.assertNotIn('expected', c['input'])

    def test_valid_observation(self):
        self.assertFalse(failures(fixture()))

    def test_stale_result_is_not_accepted(self):
        t = fixture()
        t['state']['agent_results']['fund_1']['plan_revision'] = 0
        self.assertIn('current_result_identity', failures(t))
        self.assertIn('advice_only_current_accepted', failures(t))

    def test_planned_agent_is_not_actual_agent(self):
        t = fixture()
        t['invocations'] = []
        self.assertIn('required_actual_agents', failures(t))

    def test_wrong_number_is_detected(self):
        t = fixture()
        t['state']['agent_results']['fund_1']['data']['metrics'][0]['value'] = 600001
        self.assertIn('accepted_metric_1', failures(t))

    def test_metric_omission_is_detected(self):
        t = fixture()
        t['state']['workflow_report']['response']['sections'] = []
        self.assertIn('delivered_metric_1', failures(t))

    def test_guard_rejection_is_not_success(self):
        t = fixture()
        t['state']['workflow_report']['output_guard']['status'] = 'rejected'
        self.assertIn('verified_delivery', failures(t))

    def test_unbudgeted_search_and_overlap(self):
        t = fixture()
        t['planner_observations'] = [{'domain': 'product', 'http_attempts': 2, 'budget_reservations': 1, 'shared_overlap': True}]
        self.assertIn('search_planner_budget_accounted', failures(t))
        self.assertIn('search_planner_no_shared_execution', failures(t))

    def test_accepted_rejected_review(self):
        t = fixture()
        t['state']['review_results']['fund_1']['acceptance']['status'] = 'revise'
        self.assertIn('advice_only_current_accepted', failures(t))

    def test_cross_scenario_dispatch(self):
        t = fixture()
        t['invocations'][0]['input']['upstream_results'] = {'other': {'task_id': 'other', 'run_id': 'run_2', 'plan_revision': 1, 'scenario_id': 'wrong', 'status': 'completed', 'data': {}}}
        self.assertIn('actual_dispatch_contract', failures(t))

    def test_missing_fault_is_not_exercised(self):
        self.assertIn('fault_exercised', failures(fixture(), {**RULE, 'fault_required': True}))

    def test_missing_guardrail_is_detected(self):
        t = fixture()
        t['state']['workflow_report']['stages'].pop()
        self.assertIn('guardrail_pass_boundary', failures(t))

    def test_budget_accounting_cannot_be_inferred(self):
        t = fixture()
        t['budget']['task_costs'] = {}
        self.assertIn('budget_role_and_task_accounting', failures(t))

    def test_stale_delivered_metric_detected(self):
        t = fixture()
        t['state']['workflow_report']['response']['sections'][0]['metrics'][0]['source_run_id'] = 'old'
        self.assertIn('delivered_metric_provenance', failures(t))

    def test_missing_explicit_map_is_detected(self):
        t = fixture()
        t['state']['workflow_report']['advice_binding_status']['status'] = 'explicit'
        self.assertIn('scoped_advice_binding_identity', failures(t))

    def test_missing_fact_delivery_is_detected(self):
        t = fixture()
        self.assertIn('facts_delivered', failures(t, {**RULE, 'facts_agents': ['product']}))

    def test_unrelated_retry_is_detected(self):
        t = fixture()
        t['invocations'].append(deepcopy(t['invocations'][0]))
        t['invocations'][-1]['input']['run_id'] = 'second'
        t['invocations'][-1]['output']['run_id'] = 'second'
        self.assertIn('fixed_retry_scope', failures(t))

    def test_oracle_typo_rejected(self):
        c = {'question': 'test', 'input': {'turns': [{'message': 'test'}]}, 'expected': {'turns': [{'statuses': ['completed'], 'typo': True}]}}
        with self.assertRaises(ValueError):
            validate_case(c)


if __name__ == '__main__':
    unittest.main()
