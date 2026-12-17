"""Offline staged Decision contract tests; fake HTTP transport only."""
from copy import deepcopy
from io import BytesIO
import json
import unittest

from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.engine.semantic_contracts import ContractError, Turn
from agent.supervisor.planning.semantic.catalog import from_native


def pick(tid, quote, branch=None, kinds=()):
    return {'template_id': tid, 'quote': quote, 'purpose': '요청한 상담', 'constraints': [], 'reference': '',
            'info': {'targets': [], 'product_types': list(kinds), 'institution_name': '', 'aspects': [], 'requested_limit': 0},
            'memory_policy': 'none', **({'scenario_branch': branch} if branch is not None else {})}


def first(*items, extra=''):
    return {'route': 'template', 'selections': list(items), 'excluded_agents': [], 'reference': '',
            'memory_opt_out': '', 'ambiguity': '', 'consultation_reality': 'unknown', 'reality_quote': '',
            'memory_storage_opt_out': '', 'additional_work_quote': extra}


class Transport:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, req, *, timeout):
        self.calls.append(json.loads(req.data))
        if not self.results:
            raise AssertionError('unexpected model call')
        value = self.results.pop(0)
        if isinstance(value, Exception):
            raise value
        data = {'status': 'completed', 'output': [{'content': [{'type': 'output_text', 'text': json.dumps(value)}]}]}
        return BytesIO(json.dumps(data).encode())


class StagedTests(unittest.TestCase):
    def invoke(self, question, *results):
        transport = Transport(*results)
        model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport)
        self.model, self.transport = model, transport
        return model(Turn('session', 'turn', question), from_native())

    def test_pass_one_call(self):
        q = '적금 추천해줘. 정책도 찾아줘.'
        route = self.invoke(q, first(pick('saving_recommendation', '적금 추천해줘'), pick('policy_eligibility', '정책도 찾아줘')))
        self.assertEqual([s.template_id for s in route.selections], ['saving_recommendation', 'policy_eligibility'])
        self.assertEqual(self.model.attempts, 1)
        self.assertEqual(len(self.transport.calls), 1)

    def test_scenario_one_call(self):
        q = '기존 적금 유지와 해지 후 전환 비교해줘.'
        route = self.invoke(q, first(pick('contract_switch', q)))
        self.assertEqual(len(route.selections), 1)
        self.assertEqual(self.model.attempts, 1)

    def test_extra_two_calls(self):
        core = '기존 적금 유지와 해지 후 전환 비교해줘.'
        extra = '전환하면 청년 정책도 찾아줘.'
        route = self.invoke(core + extra, first(pick('contract_switch', core), extra=extra),
                            {'selections': [pick('policy_search', extra, 'switch')], 'ambiguity': ''})
        self.assertEqual([(s.template_id, s.scenario_branch) for s in route.selections], [('contract_switch', ''), ('policy_search', 'switch')])
        self.assertEqual(self.model.attempts, 2)
        self.assertEqual(self.transport.calls[1]['text']['format']['name'], 'supervisor_additions')
        item = self.transport.calls[1]['text']['format']['schema']['properties']['selections']['items']
        enum = {tid for variant in item.get('anyOf', [item]) for tid in variant['properties']['template_id']['enum']}
        self.assertNotIn('contract_switch', enum)

    def test_first_cannot_author_scenario_branch(self):
        q = '유지와 전환 비교하고 정책도 찾아줘.'
        with self.assertRaisesRegex(ContractError, 'STAGE_ONE_BRANCH_FORBIDDEN'):
            self.invoke(q, first(pick('contract_switch', q), pick('policy_search', q, 'switch')))
        self.assertEqual(self.model.attempts, 1)

    def test_no_unquoted_extra(self):
        q = '적금 유지 또는 해지 비교'
        with self.assertRaisesRegex(ContractError, 'STAGE_ONE_EXTRA_QUOTE'):
            self.invoke(q, first(pick('contract_switch', q), extra='없는 요청'))
        self.assertEqual(self.model.attempts, 1)

    def test_second_cannot_replace_primary(self):
        q = '유지와 전환 비교. 전환 시 정책도 찾아줘.'
        extra = '전환 시 정책도 찾아줘.'
        with self.assertRaisesRegex(ContractError, 'STAGE_TWO_SCOPE_REJECTED'):
            self.invoke(q, first(pick('contract_switch', '유지와 전환 비교'), extra=extra),
                        {'selections': [pick('loan_refinance', extra, 'switch')], 'ambiguity': ''})
        self.assertEqual(self.model.attempts, 2)

    def test_wrong_branch_rejected(self):
        q = '유지와 전환 비교. 정책도 찾아줘.'
        extra = '정책도 찾아줘.'
        with self.assertRaisesRegex(ContractError, 'STAGE_TWO_SCOPE_REJECTED'):
            self.invoke(q, first(pick('contract_switch', '유지와 전환 비교'), extra=extra),
                        {'selections': [pick('policy_search', extra, 'keep')], 'ambiguity': ''})
        self.assertEqual(self.model.attempts, 2)

    def test_no_third_call_after_error(self):
        q = '유지와 전환 비교. 정책도 찾아줘.'
        extra = '정책도 찾아줘.'
        with self.assertRaises(OSError):
            self.invoke(q, first(pick('contract_switch', '유지와 전환 비교'), extra=extra), OSError('fixture failure'))
        self.assertEqual(self.model.attempts, 2)
        self.assertEqual(len(self.transport.calls), 2)

    def test_budget_count_before_network(self):
        model = OpenAIDecision(model='fixture', key='key', opener=Transport())
        model.attempts = 2
        with self.assertRaisesRegex(ContractError, 'DECISION_CALL_LIMIT'):
            model._request({}, '', {}, 'fixture')
        self.assertEqual(model.attempts, 2)

    def test_invalid_primary_blocks_second(self):
        q = '유지와 전환 비교. 정책도 찾아줘.'
        raw = first(pick('contract_switch', '유지와 전환 비교'), extra='정책도 찾아줘.')
        bad = deepcopy(raw)
        bad['selections'][0]['quote'] = '없는 내용'
        with self.assertRaises(ContractError):
            self.invoke(q, bad)
        self.assertEqual(self.model.attempts, 1)

    def test_new_scoped_scenario_with_extra(self):
        q = '월세 전세 비교. 월세로 계속 살 경우 정책도 찾아줘.'
        extra = '월세로 계속 살 경우 정책도 찾아줘.'
        result = self.invoke(q, first(pick('housing_cost_comparison', '월세 전세 비교'), extra=extra),
                             {'selections': [pick('policy_search', extra, 'rent')], 'ambiguity': ''})
        self.assertEqual([s.template_id for s in result.selections], ['housing_cost_comparison', 'policy_search'])
        self.assertEqual(self.model.attempts, 2)
