"""Natural first-turn home-saving consultation without database or model calls."""

import pytest

from api.input_confirmation import build_input_confirmation
from agent.consultation.context import collect_context, guided_plan, guided_questions, resolve_questions, values
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.tools.ports import SupervisorPorts


@pytest.mark.parametrize('question', [
    '나 월급 300만원이고 마포구에 사는 직장인인데 집 사고싶어',
    '세후 월급 300만원 받는 직장인인데 나중에 집 사려면 어떻게 모아야 할까?',
])
def test_home_purpose_survives_confirmation_and_guided_intake(question):
    confirmation = build_input_confirmation(question, 't1')
    assert confirmation['fields']['savings_purpose'] == '주택 마련'
    assert all(item['field'] != 'savings_purpose' for item in confirmation['profile_candidates'])

    context = collect_context(None, question, 't1', first=True)
    assert context['guided_kind'] == 'savings'
    decision = guided_plan('savings', context)
    assert decision['kind'] == 'ask_user'
    assert {field for item in decision['pending_input'] for field in item['fields']} == {
        'monthly_contribution_krw', 'term_months',
    }
    assert '주택' in decision['intent']['purpose']


def test_salary_and_savings_recommendation_asks_only_for_amount_and_term():
    question = '나 세후 월급 300만원이고 마포구에 사는 직장인인데 적금 추천해줘'
    confirmation = build_input_confirmation(question, 't1')
    assert confirmation['fields']['monthly_net_income_krw'] == 3_000_000
    context = collect_context(None, question, 't1', first=True)
    assert context['guided_kind'] == 'savings'
    assert {field for item in guided_questions('savings', context) for field in item['fields']} == {
        'monthly_contribution_krw', 'term_months',
    }


@pytest.mark.parametrize('reply', ['2년동안 50만원', '매달 50만원씩 2년', '50만원씩 2년'])
def test_bare_two_value_reply_completes_only_existing_savings_questions(reply):
    first = collect_context(None, '나 월급 300만원이고 집 사고싶어', 't1', first=True)
    pending = [dict(row, id=f'q{i}', status='pending', scenario_id=None)
               for i, row in enumerate(guided_questions('savings', first))]
    context = collect_context(first, reply, 't2', resume=True)
    done, partial = resolve_questions(pending, context, reply, 't2')
    assert len(done) == 2
    assert partial == {}
    assert values(context)['monthly_contribution_krw'] == 500_000
    assert values(context)['term_months'] == 24
    assert guided_plan('savings', context)['kind'] == 'submit_plan'


def test_amount_and_term_reply_fills_remaining_monthly_question():
    first = collect_context(None, '나 월급 300만원이고 집 사고싶어', 't1', first=True)
    first['facts']['term_months'] = {
        'value': 24, 'quote': '2년', 'source': 'user_reported', 'source_turn_id': 't1',
    }
    pending = [dict(row, id='q1', status='pending', scenario_id=None)
               for row in guided_questions('savings', first)]
    context = collect_context(first, '50만원씩 2년', 't2', resume=True)
    done, partial = resolve_questions(pending, context, '50만원씩 2년', 't2')
    assert done == {'q1': {'monthly_contribution_krw': 500_000}}
    assert partial == {}


def test_home_loan_and_policy_questions_do_not_enter_savings_route():
    for question in ('집 살 때 대출 자격 알려줘', '마포구 주거 정책 알려줘', '집 사고 싶지 않아'):
        assert collect_context(None, question, 't1', first=True)['guided_kind'] is None


def test_home_savings_question_reaches_supervisor_intake_without_model():
    question = '나 세후 월급 300만원이고 마포구에 사는 직장인인데 나중에 집 사려면 어떻게 모아야 할까?'
    state = {
        'messages': [{'role': 'user', 'content': question}],
        'phase': 'planning', 'consultation_id': 'home_test', 'turn_id': 't1',
        'consultation_context': collect_context(None, question, 't1', first=True),
        'memory': {},
    }
    ports = SupervisorPorts(
        get_profile_fields=lambda fields: {},
        retrieve_memory=lambda request: {'retrieval_status': 'no_match', 'retrieved': []},
    )
    supervisor = Supervisor(lambda _: (_ for _ in ()).throw(AssertionError('model called')), ports, adaptive=True)
    result = supervisor.run(state, use_graph=False)
    assert result.next_node == 'ask_user'
    assert {field for item in result.update['pending_input'] for field in item['fields']} == {
        'monthly_contribution_krw', 'term_months',
    }
