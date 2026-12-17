"""Run only against the assembled real backend, using no live LLM/DB."""
import unittest
from copy import deepcopy
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.engine.controller import TemplateSupervisor
from agent.supervisor.services.ports import SupervisorPorts
from agent.supervisor.testing.regression.test_template_runtime import state, no_llm
from agent.supervisor.engine.semantic_contracts import Route, Selection
from agent.supervisor.engine.execution.native_runtime import enforce_exclusions, choose
from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.services.profile_fields import source_with_reads
from agent.supervisor.context.profile.resolver import empty_response


def selector(*ids, info=None, optout='', exclusions=()):
    calls = []
    def select(turn, catalog):
        calls.append(turn.question)
        return Route('template', tuple(Selection(tid, turn.question, catalog[tid].title, info=info) for tid in ids),
                     excluded_agents=exclusions, memory_opt_out=optout)
    return select, calls


def no_match(_):
    return {'retrieval_status': 'no_match', 'retrieved': []}


def savings_state():
    s = state('저한테 맞는 적금 추천해줘')
    s['consultation_context']['facts'] = {
        'monthly_contribution_krw': {'value': 500000, 'source': 'user_reported', 'quote': '50만 원', 'source_turn_id': s['turn_id']},
        'term_months': {'value': 24, 'source': 'user_reported', 'quote': '2년', 'source_turn_id': s['turn_id']},
    }
    return s


class NativeReplacementTests(unittest.TestCase):
    def test_public_entrypoint_is_same(self):
        self.assertIs(Supervisor, TemplateSupervisor)
        self.assertIsNone(SupervisorPorts().resolve_context)

    def test_semantic_public_lookup_publishes_native_plan(self):
        q = '카카오뱅크 자유적금 알려줘'
        info = {'targets': [{'domain': 'product', 'name': '자유적금', 'institution_name': '카카오뱅크'}],
                'product_types': [], 'institution_name': '', 'aspects': [], 'requested_limit': 0}
        select, calls = selector('product_lookup', info=info)
        def forbidden(*a, **k):
            self.fail('Public query must not read Profile or Memory')
        ports = SupervisorPorts(get_profile_fields=forbidden, retrieve_memory=forbidden, resolve_context=forbidden)
        sup = Supervisor(no_llm, ports, adaptive=True, semantic_selector=select, semantic_enabled=True)
        s = state(q); old = deepcopy(s)
        out = sup.run(s, use_graph=False)
        self.assertEqual(out.next_node, 'plan_validator')
        self.assertEqual({t['agent'] for t in out.update['execution_plan']['tasks']}, {'product'})
        self.assertEqual(calls, [q]); self.assertEqual(s, old)

    def test_semantic_savings_uses_native_validator(self):
        select, calls = selector('saving_recommendation')
        sup = Supervisor(no_llm, SupervisorPorts(retrieve_memory=no_match), adaptive=True,
                         semantic_selector=select, semantic_enabled=True)
        s = savings_state(); old = deepcopy(s)
        out = sup.run(s, use_graph=False)
        self.assertEqual(out.next_node, 'plan_validator')
        self.assertEqual({t['agent'] for t in out.update['execution_plan']['tasks']}, {'product', 'fund'})
        self.assertEqual(len(calls), 1); self.assertEqual(s, old)

    def test_protected_and_waiting_turns_skip_semantic_call(self):
        select, calls = selector('saving_recommendation')
        sup = Supervisor(no_llm, SupervisorPorts(), adaptive=True, semantic_selector=select, semantic_enabled=True)
        s = savings_state()
        self.assertIsNone(choose(sup, s, '적금', 'contract_switch', busy=False, continuing=False, fast=None))
        self.assertIsNone(choose(sup, s, '적금', 'saving_recommendation', busy=False, continuing=True, fast=None))
        self.assertIsNone(choose(sup, s, '적금', 'saving_recommendation', busy=True, continuing=False, fast=None))
        self.assertFalse(calls)

    def test_composite_without_required_facts_is_not_published(self):
        select, calls = selector('saving_recommendation', 'policy_eligibility')
        observed = []
        def planner(ctx):
            observed.append(ctx)
            return {'kind': 'ask_user', 'reason': 'fixture'}
        sup = Supervisor(planner, SupervisorPorts(retrieve_memory=no_match), adaptive=True,
                         semantic_selector=select, semantic_enabled=True)
        q = '적금과 지원정책을 함께 추천해줘'; s = state(q)
        sup.initial(s)
        self.assertIn((sup._first_decision or {}).get('kind'), {None, 'ask_user'})
        # New contract: missing fields are handled by the locked recipe;
        # the general planner may not reinterpret a confirmed selection.
        with self.assertRaisesRegex(SupervisorContractError, 'LOCKED_PLAN_REPAIR_FORBIDDEN'):
            sup.decider({})
        self.assertEqual(observed, [])
        guidance = sup.semantic_selection.guidance()
        self.assertEqual([t['id'] for t in guidance['templates']], ['saving_recommendation', 'policy_eligibility'])
        self.assertTrue(guidance['requirements']['required_information'])
        self.assertEqual(calls, [q])

    def test_excluded_agent_plan_is_rejected(self):
        q = '적금 추천해줘, 정책은 빼줘'
        select, _ = selector('saving_recommendation', exclusions=({'agent': 'policy', 'quote': '정책은 빼줘'},))
        sup = Supervisor(no_llm, SupervisorPorts(), adaptive=True, semantic_selector=select, semantic_enabled=True)
        sup.initial(state(q))
        with self.assertRaises(SupervisorContractError):
            enforce_exclusions(sup.semantic_selection, {'kind': 'submit_plan', 'execution_plan': {'tasks': [{'agent': 'policy'}]}})

    def test_unified_profile_read_hydrates_native_snapshot(self):
        select, _ = selector('saving_recommendation')
        requests = []
        def unified(req, *, answers=None):
            requests.append(req)
            result = empty_response(req)
            result['resolved_information'] = [{'scope': 'authenticated_profile',
                'field': 'financial_profile.monthly_net_income_krw', 'value': 2500000,
                'source': 'authenticated_profile', 'source_ref': 'verified-profile-ref'}]
            return result
        sup = Supervisor(no_llm, SupervisorPorts(resolve_context=unified), adaptive=True,
                         semantic_selector=select, semantic_enabled=True)
        s = savings_state(); old = deepcopy(s)
        work = sup.initial(s)
        self.assertEqual(source_with_reads(work)['financial_profile']['monthly_net_income_krw'], 2500000)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]['contract_version'], 'context.resolve.v1')
        self.assertTrue(requests[0]['required_information'])
        self.assertTrue(requests[0]['optional_information'])
        self.assertIsNotNone(sup.semantic_selection.resolved_guidance)
        self.assertEqual(s, old)

    def test_profile_conflicting_seed_cannot_be_promoted(self):
        select, _ = selector('saving_recommendation')
        def bad(req, *, answers=None):
            result = empty_response(req)
            result['resolved_information'] = [{'scope': 'template:saving_recommendation', 'field': 'term_months',
                'value': 12, 'source': 'current_message', 'source_ref': 'test_turn_1'}]
            return result
        sup = Supervisor(no_llm, SupervisorPorts(resolve_context=bad, retrieve_memory=no_match), adaptive=True,
                         semantic_selector=select, semantic_enabled=True)
        s = savings_state()
        work = sup.initial(s)
        self.assertIsNone(sup.semantic_selection.resolved_guidance)
        self.assertEqual(work['source']['consultation_context']['facts']['term_months']['value'], 24)

    def test_memory_opt_out_restores_ports_after_run(self):
        q = '카카오뱅크 자유적금 알려줘. 과거 기억 쓰지 마'
        info = {'targets': [{'domain': 'product', 'name': '자유적금', 'institution_name': '카카오뱅크'}],
                'product_types': [], 'institution_name': '', 'aspects': [], 'requested_limit': 0}
        select, _ = selector('product_lookup', info=info, optout='과거 기억 쓰지 마')
        def forbidden(*args, **kwargs):
            self.fail('Long-term memory was called')
        ports = SupervisorPorts(retrieve_memory=forbidden, load_memory_context=forbidden)
        sup = Supervisor(no_llm, ports, adaptive=True, semantic_selector=select, semantic_enabled=True)
        out = sup.run(state(q), use_graph=False)
        self.assertEqual(out.next_node, 'plan_validator')
        self.assertIs(sup.ports, ports)
        self.assertIsNone(sup.semantic_selection)

if __name__ == '__main__':
    unittest.main()
