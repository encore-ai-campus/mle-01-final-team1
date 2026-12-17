"""Positive-asset roadmap: preserve quoted inputs; never spend one pool twice."""
from copy import deepcopy

import pytest

from agent.consultation.scope import (deterministic_calls, extract_registry, project_inputs, roadmap_ready,
                                      roadmap_values, trusted_roadmap_call, validate_roadmap_goals)
from agent.supervisor.engine.nodes.scoped_template_gate import scoped_decision

QUESTION = ('월 90만원 저축 가능하고 초기저축은 200만원이야. 1년 뒤 여행 300만원, '
            '3년 뒤 독립자금 2500만원을 같이 준비할 계획을 짜줘. 이자는 빼고 원금만으로 배분해줘.')


def make_request(question):
    reg = extract_registry(question, 'turn-1')
    state = {'phase': 'planning', 'turn_id': 'turn-1', 'consultation_context': {'scoped_registry': reg}}
    decision = scoped_decision('multi_goal_planning', question, state, {})
    assert decision is not None
    task = decision['execution_plan']['tasks'][0]
    assert task['agent'] == 'fund' and not task['depends_on']
    return reg, {**task, 'user_query': question, 'consultation_inputs': project_inputs(state, task, {})}


def test_positive_roadmap_reuses_existing_pure_fund_tool():
    reg, request = make_request(QUESTION)
    assert not roadmap_ready(reg)  # Legacy generic path still requires zero.
    values = roadmap_values(reg, QUESTION, 'turn-1')
    assert values['monthly_budget_krw'] == 900000
    assert values['initial_savings_krw'] == 2000000
    assert len(values['goals']) == 2
    calls = deterministic_calls(request)
    assert len(calls) == 1 and calls[0]['name'] == 'allocate_goal_schedule'
    goals = calls[0]['arguments']['goals']
    assert [g['initial_goal_assets_krw'] for g in goals] == [2000000, 0]
    assert trusted_roadmap_call(request, calls)
    bad = deepcopy(calls)
    bad[0]['arguments']['goals'][1]['initial_goal_assets_krw'] = 2000000
    assert not trusted_roadmap_call(request, bad)


def test_split_and_surplus_initial_pool():
    _, request = make_request(QUESTION.replace('초기저축은 200만원', '초기저축은 500만원'))
    goals = deterministic_calls(request)[0]['arguments']['goals']
    assert [g['initial_goal_assets_krw'] for g in goals] == [3000000, 2000000]
    _, request = make_request(QUESTION.replace('초기저축은 200만원', '초기저축은 3000만원'))
    goals = deterministic_calls(request)[0]['arguments']['goals']
    assert sum(g['initial_goal_assets_krw'] for g in goals) == 28000000


def test_tampered_source_and_cross_branch_fail_closed():
    _, request = make_request(QUESTION)
    bad = deepcopy(request)
    bad['consultation_inputs']['scoped_registry']['facts']['roadmap:initial_assets_krw']['value'] = 5000000
    with pytest.raises(ValueError, match='ROADMAP_INITIAL_ASSETS_UNVERIFIED'):
        deterministic_calls(bad)
    other = {**request, 'scenario_id': 'switch'}
    assert not trusted_roadmap_call(other, deterministic_calls(request))


@pytest.mark.parametrize('initial', ['초기저축은 200만원에서 300만원', '초기저축은 200만원 정도',
                                     '초기저축은 200만원, 초기저축은 300만원'])
def test_ambiguous_initial_is_not_zero(initial):
    question = QUESTION.replace('초기저축은 200만원', initial)
    reg = extract_registry(question, 'turn-1')
    assert not roadmap_ready(reg, allow_initial_assets=True)


def test_goal_shape_rejects_bool_and_duplicate_labels():
    goals = [{'label': '여행', 'amount_krw': 3000000, 'term_months': 12},
             {'label': '독립', 'amount_krw': 25000000, 'term_months': 36}]
    assert validate_roadmap_goals(goals) == goals
    bad = deepcopy(goals)
    bad[0]['amount_krw'] = True
    with pytest.raises(ValueError):
        validate_roadmap_goals(bad)
    bad = deepcopy(goals)
    bad[1]['label'] = '여행'
    with pytest.raises(ValueError):
        validate_roadmap_goals(bad)
