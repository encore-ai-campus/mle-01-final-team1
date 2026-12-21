"""Regression checks for coordination cues and dynamic graph rendering."""
from copy import deepcopy

import pytest

from agent.node_agents.reflection.context import compound_question, detect_risks, project
from agent.node_agents.reflection.node import _may_need_preparation, take_advisory
from test_adaptive_reflection import FakeReviewer, SIMPLE, issue, no_issue, single
from test_reflection_graph_stage import execute, prepare_fixture


MISSED = '청년 월세 지원 및 보증금 대출 자격이 궁금해.'
MISSING_OBJECTIVE = '보증금 대출 자격'


@pytest.mark.parametrize('question', [
    MISSED,
    MISSED.replace(' 및 ', ' 및\n'),
    MISSED.replace(' 및 ', ' (및) '),
    '적금 조건을 알려줘. 아울러 주거 지원도 궁금해.',
    '적금을 알아보고 더불어 주거 지원도 알아봐 줘.',
    'Explain savings options and housing support.',
])
def test_new_coordination_cues_reach_both_gates(question):
    data = prepare_fixture(single(question))
    assert compound_question(question)
    assert _may_need_preparation(data[0], question_reader=lambda _: question)
    assert 'POSSIBLE_OBJECTIVE_GAP' in detect_risks(project(*data))


@pytest.mark.parametrize('question', [SIMPLE, 'Explain the brand name.', 'What is a savings account?'])
def test_single_request_and_embedded_english_token_stay_cheap(question):
    data = prepare_fixture(single(question))
    assert not compound_question(question)
    assert not _may_need_preparation(data[0], question_reader=lambda _: question)
    assert not detect_risks(project(*data))


def test_missing_objective_with_coordination_is_advisory_only():
    data = prepare_fixture(single(MISSED))
    before = deepcopy(data[0])
    fake = FakeReviewer(issue(quote=MISSING_OBJECTIVE))
    handoff, diag = execute(data, fake=fake,
        preflight=lambda state: _may_need_preparation(state, question_reader=lambda _: MISSED))
    assert data[0] == before
    assert fake.calls == 1
    assert diag['execution'] == 'reviewed' and diag['hint_staged']
    assert 'POSSIBLE_OBJECTIVE_GAP' in diag['trigger_codes']
    advisory = take_advisory({**data[0], 'reflection_advisory': handoff})
    assert advisory['findings'][0]['question_quote'] == MISSING_OBJECTIVE
    assert advisory['findings'][0]['action'] == 'check_requested_coverage'
    assert set(handoff) == {'identity', 'review'}


def test_coordination_does_not_force_a_finding_or_repair():
    data = prepare_fixture(single(MISSED))
    before = deepcopy(data[0])
    fake = FakeReviewer(no_issue())
    handoff, diag = execute(data, fake=fake,
        preflight=lambda state: _may_need_preparation(state, question_reader=lambda _: MISSED))
    assert fake.calls == 1 and handoff is None
    assert diag['execution'] == 'reviewed' and diag['verdict'] == 'no_issue_detected'
    assert data[0] == before


def test_form_reply_coordination_does_not_become_new_objective():
    data = prepare_fixture(single(SIMPLE + '\n추가 답변: 월 50만원 및 3년'))
    data[0]['consultation_context'] = {'original_query': SIMPLE}
    assert not _may_need_preparation(data[0], question_reader=lambda _: data[2]['question'])
    assert not detect_risks(project(*data))


@pytest.mark.parametrize('complete', [True, False])
def test_dynamic_dispatcher_destinations_are_visible_in_real_graph(complete):
    # Import locally so the pure gate tests can run without LangGraph installed.
    from agent.graph.workflow import build_workflow

    graph = build_workflow(complete=complete, fixed_plan_retries=complete).get_graph()
    edges = {(e.source, e.target) for e in graph.edges}
    first = 'reflection_stage' if complete else 'final_advice_stage'
    assert {('dispatcher', target) for target in (
        'task_runner', 'skip_unavailable', 'replan_execution', 'replan_review',
        'clarify_work', first)} <= edges
    assert ('task_runner', 'collector') in edges
    assert ('skip_unavailable', 'collector') in edges
    assert ('collector', first) in edges
    if complete:
        assert ('collector', 'final_advice_stage') not in edges
        assert ('reflection_stage', 'final_advice_stage') in edges
        assert ('reflection_stage', 'replan_review') in edges
        assert ('output_guard', 'reflection_stage') not in edges
    else:
        assert 'reflection_stage' not in graph.nodes
        assert ('dispatcher', 'comparison') in edges
        assert ('collector', 'comparison') in edges
