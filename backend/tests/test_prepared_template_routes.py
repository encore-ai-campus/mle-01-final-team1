"""Hard consultation questions must reach their prepared templates without a planning model.

Offline: real Supervisor controller, consultation scope and template gates; the planning
model is forbidden, so any fallback to the guided LLM route fails the test.
"""
import pytest

from agent.consultation.context import collect_context
from agent.consultation.reported_contracts import has_existing_statement
from agent.consultation.requirements import drop_unpaired_sido
from agent.consultation.scope import extract_registry, update_context
from agent.graph.execution_policy import ExecutionBudget
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.tools.ports import SupervisorPorts
from api.consultation_followup_final import prepare_turn
from api.consultation_sessions import ConsultationSessions

SWITCH = ("서울 송파구에 사는 31살 직장인이에요.\n지금 푸른 정기적금에 매달 30만 원씩 1년 동안 납입해서 원금 360만 원을 모았어요. "
          "원래 2년짜리 적금이고, 가입 당시 약정금리는 연 4.2%였어요.\n그런데 지금은 더 높은 금리의 적금도 있는 것 같아서 고민이에요.\n"
          "기존 적금을 계속 유지하는 게 좋을까요? 아니면 중도해지하고 새로운 상품으로 옮기는 게 유리할까요? "
          "1년 뒤 기준으로 총자산이 어떻게 달라지는지 비교해 주세요.")
ADD = ("서울 동작구에 사는 28살 직장인이에요. 월 실수령액은 290만 원이고, 현재 우리SUPER주거래적금에 매달 30만 원씩 6개월째 납입 중이에요. "
       "계약기간은 2년이에요. 이 적금은 해지하거나 납입액을 변경하지 않고 계속 유지하고 싶어요. "
       "추가로 매달 20만 원을 더 저축할 수 있는데, 추가 저축에 적합한 상품을 추천해 주세요.")
GOALS = ("서울 성동구에 사는 26살 직장인이에요. 취업한 지 8개월 됐고 월 실수령액은 270만 원이에요. 지금 모아둔 돈은 없고 매달 최대 100만 원까지 저축할 수 있어요.\n"
         "1년 뒤 해외여행을 위해 300만 원을 모으고 싶고, 2년 뒤 독립자금도 2,000만 원 마련하고 싶어요.\n"
         "두 목표를 함께 달성할 수 있는 저축 계획을 세워주세요.")
POLICY = "저는 27살이고 영암군에 살아요. 최근에 자격증 시험을 봤는데 응시료 지원을 받을 수 있을까요?"


def no_model(_):
    raise AssertionError('prepared template fell back to the planning model')


def decide(question):
    with ConsultationSessions().checkout('prepared-template') as session:
        state, _ = prepare_turn(session, question)
    state = {**state, 'consultation_context': update_context(state, question)}
    sup = Supervisor(no_model, SupervisorPorts(), adaptive=True, budget=ExecutionBudget(seconds=60, max_calls=20))
    out = sup.run(state, use_graph=False)
    assert out.next_node == 'plan_validator'
    return out.update


def test_switch_question_runs_keep_and_switch_scenarios():
    update = decide(SWITCH)
    assert {b['id'] for b in update['scenario_state']['scenarios']} == {'keep', 'switch'}
    tasks = {t['task_id']: t for t in update['execution_plan']['tasks']}
    assert tasks['early_terms']['search_spec']['targets'] == [{'kind': 'product_name', 'name': '푸른 정기적금'}]
    assert {tasks[k]['scenario_id'] for k in ('replacement_deposit', 'replacement_saving', 'switch_projection')} == {'switch'}
    assert set(tasks['switch_projection']['depends_on']) == {'early_terms', 'replacement_deposit', 'replacement_saving'}
    assert all(t['candidate_limit'] == (0 if t['search_spec']['mode'] == 'facts' else 1)
               for t in tasks.values() if t['agent'] == 'product')


def test_maintain_and_add_question_searches_only_new_savings():
    tasks = {t['task_id']: t for t in decide(ADD)['execution_plan']['tasks']}
    assert set(tasks) == {'new_search', 'new_candidate'}
    assert tasks['new_search']['search_spec']['product_types'] == ['savings']
    assert '20만 원' in tasks['new_candidate']['objective']


def test_goal_plan_without_products_uses_roadmap_tool():
    tasks = decide(GOALS)['execution_plan']['tasks']
    assert [t['agent'] for t in tasks] == ['fund'] and tasks[0]['task_id'].endswith('template_roadmap')
    reg = extract_registry(GOALS, 't')
    assert sorted((reg['facts'][g['amount_ref']]['value'], reg['facts'][g['term_ref']]['value']) for g in reg['goals']) == [
        (3000000, 12), (20000000, 24)]


def test_goal_question_asking_for_products_stays_guided():
    question = GOALS.replace('저축 계획을 세워주세요', '적금 상품을 추천해 주세요')
    with pytest.raises(AssertionError, match='planning model'):
        decide(question)


def test_policy_question_carries_district_only_residence():
    update = decide(POLICY)
    assert [t['agent'] for t in update['execution_plan']['tasks']] == ['policy']
    facts = collect_context({}, POLICY, 't', first=True)['facts']
    assert facts['region_sigungu']['value'] == '영암군' and 'region_sido' not in facts


@pytest.mark.parametrize(('text', 'expected'), [
    ('영암군에 거주하는 27세입니다.', {'region_sigungu': '영암군'}),
    ('서울 동작구에 사는 28살 직장인이에요.', {'region_sido': '서울', 'region_sigungu': '동작구'}),
    ('부산시에 살아요.', {}),
    ('친구가 영암군에 살아요.', {}),
    ('회사가 강남구에 있어요.', {}),
])
def test_residence_extraction_never_guesses_or_borrows(text, expected):
    facts = collect_context({}, text, 't', first=True)['facts']
    assert {k: facts[k]['value'] for k in ('region_sido', 'region_sigungu') if k in facts} == expected


def test_reported_district_drops_saved_province_of_another_district():
    basic, supplied = {'region_sido': '서울', 'region_sigungu': '마포구'}, {}
    drop_unpaired_sido(basic, supplied, {'region_sigungu': '영암군'})
    assert basic == {'region_sigungu': '마포구'}
    basic = {'region_sido': '전남', 'region_sigungu': '영암군'}
    drop_unpaired_sido(basic, supplied, {'region_sigungu': '영암군'})
    assert basic['region_sido'] == '전남'


@pytest.mark.parametrize('text', ['매달 30만 원씩 1년 동안 납입해서 모았어요.', '30만원씩 6개월째 납입 중이에요.'])
def test_existing_contract_statement_forms(text):
    assert has_existing_statement(text)
