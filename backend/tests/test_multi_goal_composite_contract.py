import pytest

from agent.consultation.scope import (
    ROADMAP_MARKER, TASK_PREFIX, deterministic_calls, extract_registry,
    trusted_roadmap_call,
)


def request(question):
    registry = extract_registry(question, 'turn_multi_goal')
    return {
        'task_id': TASK_PREFIX + 'template_roadmap',
        'run_id': 'run_multi_goal',
        'plan_revision': 1,
        'scenario_id': None,
        'objective': ROADMAP_MARKER + ' 사용자 진술 기반 복수 목표 배분',
        'user_query': question,
        'consultation_inputs': {'scoped_registry': registry},
    }


def test_multi_goal_roadmap_uses_registered_budget_tool_with_zero_initial_assets():
    question = (
        '여행자금 600만원을 12개월 안에 모으고 독립자금 1500만원을 24개월 안에 모으고 싶어. '
        '월 80만원씩 저축할 수 있고 초기 자금은 0원이야.'
    )
    payload = request(question)
    calls = deterministic_calls(payload)
    assert calls is not None
    assert len(calls) == 1
    assert calls[0]['name'] == 'allocate_goal_budget'
    args = calls[0]['arguments']
    assert args['available_assets_krw'] == {'quote': '0원'}
    assert args['monthly_budget_krw'] == {'quote': '80만원'}
    assert len(args['goals']) == 2
    assert all(type(row['allocated_initial_krw']) is int for row in args['goals'])
    assert [row['priority'] for row in args['goals']] == [1, 2]
    assert trusted_roadmap_call(payload, calls)


def test_multi_goal_roadmap_allocates_initial_assets_once_by_earliest_deadline():
    question = (
        '여행자금 600만원을 12개월 안에 모으고 독립자금 1500만원을 24개월 안에 모으고 싶어. '
        '월 80만원씩 저축할 수 있고 초기 자금은 700만원이야.'
    )
    payload = request(question)
    calls = deterministic_calls(payload)
    assert calls and calls[0]['name'] == 'allocate_goal_budget'
    rows = calls[0]['arguments']['goals']
    assert sum(row['allocated_initial_krw'] for row in rows) == 7000000
    assert rows[0]['allocated_initial_krw'] == 6000000
    assert rows[1]['allocated_initial_krw'] == 1000000
    assert trusted_roadmap_call(payload, calls)


def test_multi_goal_roadmap_rejects_tampered_goal_or_budget_quotes():
    question = (
        '여행자금 600만원을 12개월 안에 모으고 독립자금 1500만원을 24개월 안에 모으고 싶어. '
        '월 80만원씩 저축할 수 있고 초기 자금은 700만원이야.'
    )
    payload = request(question)
    payload['consultation_inputs']['scoped_registry']['facts']['roadmap:monthly_budget_krw']['quote'] = '90만원'
    with pytest.raises(ValueError, match='ROADMAP_INITIAL_ASSETS_UNVERIFIED'):
        deterministic_calls(payload)
