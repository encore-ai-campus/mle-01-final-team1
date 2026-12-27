"""A savings recommendation's principal step is the user's monthly amount x period.

Interest belongs to the candidate calculation. A tool-selection model that also
adds a rate-less maturity to the principal step must not turn that step into a
question about an annual rate. Offline only.
"""
from types import SimpleNamespace

import pytest

from agent.consultation.scope import SAVINGS_PRINCIPAL_OBJECTIVE, deterministic_calls
from agent.node_agents.fund_agent import run_fund_agent
from tests.test_template_scoped_inputs import choose, run_graph


class OverSelecting:
    """Principal plus an unrequested standalone maturity with no stated rate."""

    calls = 0

    def bind_tools(self, tools, tool_choice=None):
        return self

    def invoke(self, messages, config=None):
        type(self).calls += 1
        refs = {f: {'ref': f'consultation.{f}.value'} for f in ('monthly_contribution_krw', 'term_months')}
        return SimpleNamespace(invalid_tool_calls=[], tool_calls=[
            {'name': 'calculate_savings_principal', 'args': {'arguments': refs, 'alias': 'principal'}},
            {'name': 'calculate_savings_maturity', 'args': {'arguments': dict(refs), 'alias': 'maturity'}},
        ])


def _row(value, quote):
    return {'value': value, 'quote': quote, 'source': 'user_reported', 'source_turn_id': 't2'}


def _request(inputs, **extra):
    return {'task_id': 'principal_check', 'run_id': 'r1', 'plan_revision': 1, 'scenario_id': None,
            'objective': SAVINGS_PRINCIPAL_OBJECTIVE + 'savings 후보 검색; 기간 18개월, 금액 300000원.',
            'user_query': '한 달에 30만 원씩 1년 6개월 넣을게요. 개설한 날 첫 30만 원을 붓고 세전 이자도 보고 싶어요.',
            'profile_view': {}, 'source_quotes': [], 'consultation_inputs': inputs, **extra}


INPUTS = {'monthly_contribution_krw': _row(300_000, '30만 원'), 'term_months': _row(18, '1년 6개월')}


def test_principal_step_ignores_an_added_maturity():
    OverSelecting.calls = 0
    out = run_fund_agent(_request(INPUTS), model=OverSelecting())
    assert OverSelecting.calls == 0
    assert out['status'] == 'completed' and not out['needed_fields']
    calc, = out['data']['calculations']
    assert calc['tool'] == 'calculate_savings_principal'
    assert calc['data']['principal_krw'] == 5_400_000


@pytest.mark.parametrize('request_', [
    _request({**INPUTS, 'term_months': {**_row(18, '1년 6개월'), 'source': 'profile'}}),
    _request({**INPUTS, 'monthly_contribution_krw': _row(300_000, '35만 원')}),
    _request({'term_months': _row(18, '1년 6개월')}),
    _request(INPUTS, candidate_scope={'candidate_ref': 'x'}),
    _request(INPUTS, scenario_id='a'),
    {**_request(INPUTS), 'objective': '예치 원금 확인. savings 후보 검색'},
    {**_request(INPUTS), 'task_id': 'candidate_calculation'},
])
def test_unverified_or_other_tasks_keep_the_model_path(request_):
    assert deterministic_calls(request_) is None


def test_recommendation_answer_has_no_rate_question(monkeypatch):
    from tests import test_template_scoped_inputs as graph
    monkeypatch.setattr(graph, 'Fund', OverSelecting)
    question = '월 40만원으로 18개월 적금 추천해 주세요. 세전 이자도 궁금해요.'
    result, _ = run_graph(question, choose(('saving_recommendation', question)))
    tasks = {t['task_id']: t for t in result['execution_plan']['tasks']}
    assert tasks['principal_check']['status'] == 'completed'
    principal = result['agent_results']['principal_check']
    assert principal['status'] == 'completed'
    assert [c['data']['principal_krw'] for c in principal['data']['calculations']] == [7_200_000]
    assert not [q for q in result.get('pending_input') or [] if 'annual_rate_pct' in q.get('fields', [])]
