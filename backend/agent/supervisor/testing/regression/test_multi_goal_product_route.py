"""A multi-goal plan that also asks for products reaches the per-goal recipe.

Runs the production strict runtime (no planner) with a fixed selection; no LLM,
DB or network. Phrasings differ from the E2E golden questions on purpose.
"""
import pytest

from agent.consultation.scope import update_context
from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.services.ports import SupervisorPorts
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.testing.regression.test_semantic_integration import no_match, selector
from agent.supervisor.testing.regression.test_template_runtime import state

PRODUCT_GOALS = ('월 실수령 250만 원이고 모아둔 돈은 없어요. 매달 최대 90만 원 저축할 수 있어요. '
                 '1년 뒤 여행자금 240만 원, 3년 뒤 결혼자금 2,500만 원을 모으고 싶은데 '
                 '어떤 적금에 나눠 넣으면 좋을지 이자까지 알려주세요.')
PRINCIPAL_ONLY = ('월 100만 원씩 저축할 수 있고 지금 모은 돈은 없어요. 여행 비용 300만 원은 1년 뒤에, '
                  '독립 자금 2,000만 원은 2년 뒤에 필요해요. 월별로 얼마씩 나눠야 할지 알려주세요.')


def run(question):
    s = state(question)
    s['consultation_context'] = update_context(s, question)
    select, _ = selector('multi_goal_planning')
    sup = Supervisor(None, SupervisorPorts(retrieve_memory=no_match), adaptive=True,
                     semantic_selector=select, semantic_enabled=True)
    return sup.run(s, use_graph=False)


def test_product_request_gets_a_search_and_calculation_per_goal():
    out = run(PRODUCT_GOALS)
    assert out.next_node == 'plan_validator'
    tasks = out.update['execution_plan']['tasks']
    searches = [t for t in tasks if t['agent'] == 'product']
    funds = [t for t in tasks if t['agent'] == 'fund']
    assert len(searches) == len(funds) == 2
    # Each calculation reads only its own goal's search.
    assert sorted(f['depends_on'][0] for f in funds) == sorted(s['task_id'] for s in searches)
    assert '12개월' in searches[0]['objective'] and '36개월' in searches[1]['objective']


def test_principal_only_request_keeps_the_native_roadmap():
    tasks = run(PRINCIPAL_ONLY).update['execution_plan']['tasks']
    assert [t['agent'] for t in tasks] == ['fund']
    assert tasks[0]['objective'].startswith('[principal_roadmap]')


def test_other_gate_refusals_stay_closed():
    # An ambiguous initial pool is not a product request; it must not fall through.
    ambiguous = PRODUCT_GOALS.replace('모아둔 돈은 없어요', '초기저축은 200만원 정도 있어요')
    with pytest.raises(SupervisorContractError, match='LOCKED_'):
        run(ambiguous)
