"""Offline checks for the new pure modules. No provider or DB access."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier
import unittest
from unittest.mock import patch

from agent.graph.execution_policy import ExecutionBudget, BudgetExceeded, budget_scope, current_budget, model_open
from agent.node_agents.search.adaptive_selector import public_selector
from agent.supervisor.adaptive_decision import public_rate_query, fast_decision, parse_context_decision
from api.consultation_sessions import ConsultationSessions, SessionError


class AdaptiveExecutionTests(unittest.TestCase):
    def test_exact_rate_question(self):
        q = public_rate_query('금리 높은 적금 3개 추천해줘')
        self.assertEqual(q.spec(), {'mode':'recommendations','product_types':['savings'],
                                     'requested_limit':3})
        self.assertIsNone(q.sort_field)
        self.assertEqual(public_rate_query('최고금리 높은 적금 3개 추천해줘').sort_field, 'max_rate')
        q = public_rate_query('1년 적금 중에 기본금리 높은 상품 두 개 알려줘')
        self.assertEqual(q.spec()['filters'], [{'field':'term_months','op':'eq','value':12}])
        self.assertEqual(q.sort_field, 'base_rate')
        self.assertEqual(q.count, 2)

    def test_public_rate_with_superlative_and_display_fields(self):
        question = ('12개월 정기적금 중 기본금리가 가장 높은 상품 3개를 찾아줘. '
                    '은행명, 가입 기간, 기본금리, 출처도 같이 보여줘.')
        query = public_rate_query(question)
        self.assertIsNotNone(query)
        self.assertEqual(query.spec(), {
            'mode': 'recommendations', 'product_types': ['savings'],
            'sort': [{'field': 'base_rate', 'direction': 'desc'}],
            'filters': [{'field': 'term_months', 'op': 'eq', 'value': 12}],
            'requested_limit': 3,
        })
        self.assertIsNone(public_rate_query('금리가 가장 높은 예금 3개 추천해줘').sort_field)

    def test_public_loan_ranks_by_lowest_disclosed_rate(self):
        questions = (
            '대출 중 이자가 가장 적은 상품 3개를 찾아줘. 은행명, 최저금리, 출처도 같이 보여줘.',
            '전세자금대출을 이자가 적은 순서대로 추천해줘',
            '금리가 가장 낮은 전세대출 세 개 추천해줘',
            '대출 금리가 낮은 순서로 보여줘',
            '금리 낮은 대출 추천해줘',
            '대출 최저금리 순으로 3개 정렬해줘',
        )
        for question in questions:
            with self.subTest(question=question):
                query = public_rate_query(question)
                self.assertIsNotNone(query)
                self.assertEqual(query.spec(), {
                    'mode': 'recommendations', 'product_types': ['loan'],
                    'sort': [{'field': 'min_rate', 'direction': 'asc'}],
                    'filters': [{'field': 'loan_subtype', 'op': 'eq', 'value': 'rent_loan'}],
                    'requested_limit': 3,
                })

    def test_public_loan_selector_uses_only_the_catalog_rate_path(self):
        budget = ExecutionBudget()
        budget.choose_route('public_rate', 'test')
        hit = {'source_id': 'loan-1', 'eligibility': {'status': 'eligible'},
               'availability': 'active', 'evidence_refs': ['test-ref']}
        spec = {'mode': 'recommendations', 'product_types': ['loan'],
                'sort': [{'field': 'min_rate', 'direction': 'asc'}],
                'filters': [{'field': 'loan_subtype', 'op': 'eq', 'value': 'rent_loan'}]}
        context = {'domain': 'product', 'search_spec': spec, 'hits': [hit], 'candidate_limit': 1}
        with budget_scope(budget), patch('agent.node_agents.search.adaptive_selector.live_review') as review:
            self.assertEqual(public_selector(context)['selected'][0]['source_id'], 'loan-1')
            review.assert_not_called()
            context['search_spec'] = {**spec, 'filters': [{'field': 'loan_subtype', 'op': 'eq', 'value': 'credit_loan'}]}
            public_selector(context)
            review.assert_called_once_with(context)

    def test_qualifiers_never_shortcut(self):
        for q in ['나에게 맞는 금리 높은 적금 3개 추천해줘', '청년 정책 적금 추천해줘',
                  '금리 높은 적금 3개 추천해줘 그리고 대출도 찾아줘',
                  '금리 높은 적금 3개 추천하지 마',
                  '아까 추천한 적금 중 최고금리 높은 상품 알려줘', '우대조건 없는 적금 3개 추천해줘',
                  '금리 높은 적금 4개 추천해줘', '기존 적금 해지하고 금리 높은 적금 3개 추천해줘',
                  '총이자가 가장 적은 대출 3개 추천해줘', '금리가 가장 낮은 신용대출 추천해줘',
                  '이자가 적은 대출을 내 소득에 맞춰 추천해줘', '이자가 적은 대출로 갈아타게 추천해줘']:
            self.assertIsNone(public_rate_query(q), q)

    def test_fast_route_guards_and_repeat_public_rate(self):
        q = '금리 높은 적금 3개 추천해줘'
        state = {'phase':'planning','messages':[{'type':'human','content':q}]}
        route, decision = fast_decision(state, q)
        self.assertEqual(route, 'public_rate')
        self.assertEqual(decision['execution_plan']['tasks'][0]['agent'], 'product')
        for change in [{'phase':'executing'}, {'phase':'waiting_for_user'},
                       {'pending_input':[{'question':'확인'}]},
                       {'consultation_context':{'historical_advice_ref':'old'}},
                       {'intent':{'profile_update_status':'waiting'}},
                       {'execution_plan':{'tasks':[{}]}}]:
            self.assertEqual(fast_decision({**state,**change},q), (None,None))
        repeat = {**state, 'messages': [*state['messages'], {'type':'ai','content':'이전 답변'}, *state['messages']],
                  'memory': {'last_advice_ref':'old'}}
        self.assertEqual(fast_decision(repeat, q), (route, decision))
        self.assertEqual(fast_decision(state,'예금과 적금의 차이가 뭐야?')[0], 'direct')
        self.assertEqual(fast_decision(repeat,'예금과 적금의 차이가 뭐야?'), (None,None))

    def test_read_only_context_contract(self):
        allowed = {'financial_profile.monthly_net_income_krw'}
        result = parse_context_decision({'profile_fields':list(allowed),'memory_query':'저축 목표'}, allowed)
        self.assertEqual(result.memory_query,'저축 목표')
        for invalid in [{'profile_fields':['forbidden'],'memory_query':''},
                        {'profile_fields':[],'memory_query':'','write':True},
                        {'profile_fields':list(allowed)*2,'memory_query':''}]:
            with self.assertRaises(ValueError):
                parse_context_decision(invalid, allowed)

    def test_atomic_budget(self):
        budget = ExecutionBudget(seconds=30,max_calls=3)
        barrier = Barrier(8)
        def attempt(_):
            barrier.wait()
            try:
                budget.reserve('test',120)
                return True
            except BudgetExceeded:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(attempt, range(8))),3)
        self.assertEqual(budget.report()['llm_calls'],3)
        self.assertEqual(budget.report()['budget_error'],'LLM_BUDGET_EXCEEDED')

    def test_only_final_answer_reserves_budget(self):
        # Collector acceptance is deterministic and reserves no LLM call/time.
        budget = ExecutionBudget(seconds=60,max_calls=4,terminal_calls=1,review_calls=1,review_seconds=10)
        self.assertEqual((budget.review_calls,budget.review_seconds),(0,0))
        self.assertEqual(budget.reserved_for('fund'),(0,1))
        self.assertTrue(budget.can_work(min_calls=3))
        self.assertFalse(budget.can_work(min_calls=4))
        for _ in range(3):
            budget.reserve('fund',30)
        with self.assertRaises(BudgetExceeded):
            budget.reserve('fund',30)
        self.assertEqual(budget.report()['budget_error'],'WORK_BUDGET_RESERVED')
        budget.reserve('final_advice',30)
        self.assertEqual(budget.report()['llm_calls'],4)
        tiny = ExecutionBudget(seconds=30,max_calls=2,terminal_calls=1,review_calls=4)
        self.assertEqual((tiny.terminal_calls,tiny.review_calls),(1,0))

    def test_deadline_and_scope(self):
        b = ExecutionBudget(seconds=10,max_calls=1)
        @contextmanager
        def opener(req,*,timeout):
            self.assertLessEqual(timeout,10)
            yield 'response'
        with budget_scope(b):
            self.assertIs(current_budget(), b)
            with model_open(None,timeout=120,role='test',opener=opener) as result:
                self.assertEqual(result,'response')
            with self.assertRaises(BudgetExceeded):
                with model_open(None,timeout=120,role='test',opener=opener):
                    self.fail('network must not be opened')
        self.assertIsNone(current_budget())
        b.deadline = b.start-1
        with self.assertRaises(BudgetExceeded): b.ensure_time()
        self.assertEqual(b.report()['budget_error'],'DEADLINE_EXCEEDED')

    def test_session_isolation_and_busy(self):
        store = ConsultationSessions(max_sessions=2,ttl_seconds=60)
        with store.checkout('owner') as session:
            sid = session.consultation_id
            session.commit('질문', {'final_advice':{'validation':'passed','advice_id':'a'},'scenario_state':None}, {'answer':'답변'})
            with self.assertRaisesRegex(SessionError,'CONSULTATION_BUSY'):
                with store.checkout('owner',sid): pass
            with self.assertRaisesRegex(SessionError,'CONSULTATION_UNAVAILABLE'):
                with store.checkout('other',sid): pass
        with store.checkout('owner',sid) as session:
            self.assertEqual(len(session.input_state()['messages']),2)
            self.assertEqual(session.input_state()['memory']['last_advice_ref'],'a')
            self.assertEqual(session.load_advice('a')['status'],'found')
            self.assertEqual(session.load_advice('other')['status'],'unavailable')
            state = session.input_state(); state['messages'].clear()
            self.assertEqual(len(session.messages),2)

    def test_session_ttl_and_capacity(self):
        store = ConsultationSessions(max_sessions=1,ttl_seconds=60)
        with store.checkout('owner') as session:
            sid = session.consultation_id
            with self.assertRaisesRegex(SessionError,'CONSULTATION_CAPACITY'):
                with store.checkout('other'): pass
        session.touched -= 61
        with self.assertRaisesRegex(SessionError,'CONSULTATION_UNAVAILABLE'):
            with store.checkout('owner',sid): pass


if __name__ == '__main__':
    unittest.main()
