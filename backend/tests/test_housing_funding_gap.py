"""Jeonse loan consultation: when the deposit and own funds are both stated, the
funding gap is computed as plain arithmetic by the Fund tool. Offline only."""
import pytest

from agent.consultation.scope import deterministic_calls
from agent.node_agents.fund_agent import run_fund_agent
from agent.supervisor.planning.engine import PlanningEngine


def _engine():
    return PlanningEngine.from_fixture({'financial_profile': {'monthly_net_income_krw': 3000000, 'holdings': []},
                                        'basic_profile': {'birth_date': '1997-03-01'}})


def _row(value, quote):
    return {'value': value, 'quote': quote, 'source': 'user_reported', 'source_turn_id': 't1'}


def test_plan_computes_gap_not_loan_limit():
    r, _ = _engine().run('전세보증금은 1억 8천만 원이고 자기자금은 6천만 원 있어요. 받을 수 있는 전세대출 있을까요?')
    assert r['template_id'] == 'loan_eligibility'
    tasks = {t['task_id']: t for t in r['execution_plan']['tasks']}
    need = tasks['loan_need']['objective']
    assert '180000000원' in need and '60000000원' in need and '120000000원' in need
    assert '승인' in need and '단순 부족액' in tasks['loan_search']['objective']


def test_stated_loan_amount_keeps_ordinary_need_task():
    r, _ = _engine().run('필요한 대출액은 7천만 원이에요. 받을 수 있는 전세대출 있을까요?')
    need = {t['task_id']: t for t in r['execution_plan']['tasks']}['loan_need']['objective']
    assert '70000000원' in need and '부족액 산술' not in need


def _request(inputs):
    return {'task_id': 'loan_need', 'run_id': 'r1', 'plan_revision': 1, 'scenario_id': None,
            'objective': '전세보증금 부족액 산술 계산', 'user_query': 'q', 'profile_view': {},
            'source_quotes': [], 'consultation_inputs': inputs}


def test_fund_gap_is_deterministic_from_quoted_inputs():
    inputs = {'jeonse_deposit_krw': _row(95_000_000, '9,500만 원'), 'own_funds_krw': _row(25_000_000, '2,500만 원')}
    assert deterministic_calls(_request(inputs))[0]['name'] == 'calculate_housing_funding_gap'
    out = run_fund_agent(_request(inputs), model=None)
    assert out['status'] == 'completed'
    assert out['data']['calculations'][0]['data']['funding_gap_krw'] == 70_000_000


@pytest.mark.parametrize('inputs', [
    {'jeonse_deposit_krw': _row(95_000_000, '9,500만 원')},
    {'jeonse_deposit_krw': _row(95_000_000, '9천만 원'), 'own_funds_krw': _row(25_000_000, '2,500만 원')},
    {'jeonse_deposit_krw': {**_row(95_000_000, '9,500만 원'), 'source': 'derived'}, 'own_funds_krw': _row(25_000_000, '2,500만 원')},
])
def test_unverified_inputs_do_not_take_the_direct_path(inputs):
    assert deterministic_calls(_request(inputs)) is None


def test_full_graph_answer_states_gap_as_arithmetic():
    from tests.test_template_scoped_inputs import choose, run_graph
    question = '전세보증금이 2억 3천만원인 집을 보고 있어요. 자기자금은 8천만원이고 무주택이에요. 받을 수 있는 전세자금대출 알려주세요.'
    result, _ = run_graph(question, choose(('loan_eligibility', question)))
    answer = result['workflow_report']['response']['answer']
    assert '보증금 대비 부족 자금 150,000,000원' in answer
    assert '대출 승인 가능액이 아닙니다' in answer
