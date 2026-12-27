"""A recommendation's principal step executes only its own principal tool.

Interest and maturity belong to the candidate tasks. When the tool-selection
model also adds a maturity call to the principal step, that call is not run,
so the step neither asks for a rate nor reports a partial calculation. A
failing or missing principal tool keeps the ordinary questions, and other
tasks are unaffected. Offline only.
"""
from types import SimpleNamespace

import pytest

from agent.consultation.scope import (DEPOSIT_PRINCIPAL_OBJECTIVE, DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE,
                                      SAVINGS_PRINCIPAL_OBJECTIVE, principal_step_tool)
from agent.node_agents.fund_agent import run_fund_agent


class Scripted:
    """Replies with fixed tool calls; counts invocations."""

    def __init__(self, *calls):
        self.calls, self.invoked = calls, 0

    def bind_tools(self, tools, tool_choice=None):
        return self

    def invoke(self, messages, config=None):
        self.invoked += 1
        return SimpleNamespace(invalid_tool_calls=[], tool_calls=[
            {'name': name, 'args': {'arguments': args, 'alias': alias}} for name, alias, args in self.calls])


def q(text):
    return {'quote': text}


SAVINGS_TEXT = '매달 35만 원씩 18개월 동안 부을 적금을 골라 주세요. 이자가 얼마나 붙는지도 알고 싶어요.'
SAVINGS_PRINCIPAL = ('calculate_savings_principal', 'principal',
                     {'monthly_contribution_krw': q('35만 원'), 'term_months': q('18개월')})
SAVINGS_EXTRA = ('calculate_savings_maturity', 'maturity',
                 {'monthly_contribution_krw': q('35만 원'), 'term_months': q('18개월')})

DEPOSIT_TEXT = '예금으로 굴릴 돈이 900만 원인데 그중 비상금 200만 원은 빼고 1년짜리 예금을 알아봐 주세요.'
DEPOSIT_PRINCIPAL = ('calculate_deposit_allocation', 'allocation',
                     {'deposit_total_krw': q('900만 원'), 'emergency_reserve_krw': q('200만 원')})
DEPOSIT_EXTRA = ('calculate_deposit_maturity', 'maturity',
                 {'term_months': q('1년')})


def request(text, objective, task_id='principal_check', **extra):
    return {'task_id': task_id, 'run_id': 'r1', 'plan_revision': 1, 'scenario_id': None,
            'objective': objective, 'user_query': text, 'profile_view': {},
            'source_quotes': [text], 'consultation_inputs': {}, **extra}


SAVINGS_OBJECTIVE = SAVINGS_PRINCIPAL_OBJECTIVE + 'savings 후보 검색; 기간 18개월, 금액 350000원.'
DEPOSIT_OBJECTIVE = DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE + 'deposit 후보 검색; 기간 12개월, 금액 7000000원.'


def tools(out):
    return [(c['tool'], c['status']) for c in out['data']['calculations']]


def test_savings_principal_step_skips_an_added_maturity():
    model = Scripted(SAVINGS_PRINCIPAL, SAVINGS_EXTRA)
    out = run_fund_agent(request(SAVINGS_TEXT, SAVINGS_OBJECTIVE), model=model)
    assert model.invoked == 1
    assert out['status'] == 'completed'
    assert tools(out) == [('calculate_savings_principal', 'completed')]
    assert out['data']['calculations'][0]['data']['principal_krw'] == 6_300_000
    assert not out['needed_fields'] and not out['data']['missing_requirements']
    assert 'annual_rate_pct' not in str(out['data'])


def test_deposit_principal_step_skips_an_added_maturity():
    model = Scripted(DEPOSIT_PRINCIPAL, DEPOSIT_EXTRA)
    out = run_fund_agent(request(DEPOSIT_TEXT, DEPOSIT_OBJECTIVE), model=model)
    assert out['status'] == 'completed'
    assert tools(out) == [('calculate_deposit_allocation', 'completed')]
    assert out['data']['calculations'][0]['data']['principal_krw'] == 7_000_000
    assert not out['needed_fields'] and not out['data']['missing_requirements']


def test_deposit_principal_without_reserve_is_recognised():
    objective = DEPOSIT_PRINCIPAL_OBJECTIVE + 'deposit 후보 검색; 기간 12개월, 금액 미확인원.'
    assert principal_step_tool(request(DEPOSIT_TEXT, objective)) == 'calculate_deposit_allocation'


def test_failing_principal_tool_still_asks():
    # The stated reserve exceeds the stated total: the principal itself is blocked.
    text = '예금에 넣을 돈은 150만 원이고 비상금은 400만 원 남길게요. 6개월 예금을 찾아 주세요.'
    model = Scripted(('calculate_deposit_allocation', 'allocation',
                      {'deposit_total_krw': q('150만 원'), 'emergency_reserve_krw': q('400만 원')}), DEPOSIT_EXTRA)
    out = run_fund_agent(request(text, DEPOSIT_OBJECTIVE), model=model)
    assert out['status'] == 'needs_input'
    assert 'emergency_reserve_krw' in out['needed_fields']
    assert [t for t, _ in tools(out)] == ['calculate_deposit_allocation']


def test_unquoted_principal_input_still_asks():
    text = '적금을 2년 정도 들고 싶어요. 이자도 같이 계산해 주세요.'
    model = Scripted(('calculate_savings_principal', 'principal',
                      {'monthly_contribution_krw': q('27만 원'), 'term_months': q('2년')}), SAVINGS_EXTRA)
    out = run_fund_agent(request(text, SAVINGS_OBJECTIVE), model=model)
    assert out['status'] != 'completed'


def test_missing_principal_tool_keeps_the_model_calls():
    model = Scripted(SAVINGS_EXTRA)
    out = run_fund_agent(request(SAVINGS_TEXT, SAVINGS_OBJECTIVE), model=model)
    # The existing fallback may add the principal beside it; the maturity question stays.
    assert tools(out)[0] == ('calculate_savings_maturity', 'needs_input')
    assert out['status'] == 'needs_input'


def test_dropped_result_still_referenced_keeps_all_calls():
    model = Scripted(('calculate_savings_maturity', 'maturity', SAVINGS_EXTRA[2]),
                     ('calculate_savings_principal', 'principal',
                      {'monthly_contribution_krw': {'ref': 'result.maturity.monthly_contribution_krw'},
                       'term_months': q('18개월')}))
    out = run_fund_agent(request(SAVINGS_TEXT, SAVINGS_OBJECTIVE), model=model)
    assert 'calculate_savings_maturity' in [t for t, _ in tools(out)]


@pytest.mark.parametrize('req', [
    request(SAVINGS_TEXT, SAVINGS_OBJECTIVE, task_id='candidate_calculation'),
    request(SAVINGS_TEXT, SAVINGS_OBJECTIVE, task_id='calculation'),
    request(SAVINGS_TEXT, SAVINGS_OBJECTIVE, scenario_id='a'),
    request(SAVINGS_TEXT, '배정된 단일 후보의 예상 세전·세후 만기금. ' + SAVINGS_OBJECTIVE),
])
def test_other_tasks_run_every_selected_call(req):
    assert principal_step_tool(req) is None
    out = run_fund_agent(req, model=Scripted(SAVINGS_PRINCIPAL, SAVINGS_EXTRA))
    assert [t for t, _ in tools(out)] == ['calculate_savings_principal', 'calculate_savings_maturity']
    assert out['status'] == 'needs_input'
