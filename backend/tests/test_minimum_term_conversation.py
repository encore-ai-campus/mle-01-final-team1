"""The reported conversation: "30만원씩 3년 이상" must end the question loop.

Real session, Profile questions, Supervisor, LangGraph, Search engine and Fund
tools. Only the Profile database, the catalogue rows and model replies are fixed.
"""
import json
from uuid import uuid4

import pytest

from agent.graph.workflow import build_workflow
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.fund_agent.fund_agent_main import build_fund_binding
from agent.node_agents.search.bindings import build_search_bindings
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.supervisor.testing.regression.test_template_runtime import no_llm
from agent.supervisor.tools.ports import SupervisorPorts
import api.chat as chat_api
from api.consultation_followup_final import commit_turn, prepare_turn
from api.consultation_sessions import ConsultationSessions
from tests.test_input_scope_guardrail import chat_client  # noqa: F401 - fixture
from tests.test_profile_graph_bridge import bind, supervisor
from tests.test_replan_budget import AS_OF
from tests.test_template_scoped_inputs import SAVING, Fund, catalogue_row, choose, profile

QUESTION = '월에 30씩 넣을 만한 적금을 추천해줘'


def catalogue(*terms):
    """One product per term; the 24-month one has the most attractive rate."""
    def retrieve(request):
        hits = []
        for term in terms:
            row = catalogue_row({'search_spec': {'product_types': ['savings'],
                                                 'filters': [{'field': 'term_months', 'value': term}]}})
            pid = f'fss:savings:{term:03d}'
            row = json.loads(json.dumps(row).replace('fss:savings:001', pid))
            row['options'][0]['base_rate'] = 3.9 if term == 24 else 3.0
            hits.append(product_hit(row, AS_OF))
        return {'outcome': 'found', 'facts': [], 'warnings': [], 'hits': hits}
    return retrieve


def pick(context):
    return {'mode': 'recommendations', 'needed_fields': [],
            'selected': [{'source_id': h['source_id'], 'reason': '조건 부합'} for h in context['hits']]}


def converse(answer, *terms):
    owner, select = uuid4(), choose((SAVING, QUESTION))
    with ConsultationSessions().checkout('minimum') as session:
        state, _ = prepare_turn(session, QUESTION)
        ports, *_ = bind(state, owner=owner, agent=profile(owner))
        first = supervisor(ports, select).run(state, use_graph=False)
        asked = [q['fields'] for q in first.update['pending_input']]
        waiting = {**state, **first.update, 'phase': 'waiting_for_user', 'workflow_report': {'status': 'waiting_for_user'}}
        commit_turn(session, QUESTION, waiting, {'answer': '추가 확인'})

        state, partial = prepare_turn(session, answer, clarification_reply=True)
        assert not partial and all(q['status'] == 'resolved' for q in state['pending_input'])
        ports, *_ = bind(state, owner=owner, agent=profile(owner))
        retrieve = catalogue(*terms)
        agents = build_search_bindings(product_searcher=retrieve, policy_searcher=retrieve,
                                       product_selector=pick, policy_selector=pick)
        agents['fund'] = build_fund_binding(Fund())
        graph = build_workflow(supervisor_factory=lambda: supervisor(ports, no_llm), agents=agents, complete=True,
                               fixed_plan_retries=True, advice_model=ReplayModel())
        return asked, graph.invoke(state, config={'recursion_limit': 128})


def calculated_terms(result, tool):
    return {evidence['inputs']['term_months'] for output in result['agent_results'].values()
            for evidence in (output['data'].get('calculation_evidence') or {}).values() if evidence['tool'] == tool}


def test_reported_conversation_reaches_an_answer_with_longer_products():
    asked, result = converse('30만원씩 3년 이상', 24, 36, 60)
    assert asked == [['monthly_contribution_krw'], ['term_months']]
    assert result['final_advice']['validation'] == 'passed'
    assert not [q for q in result['pending_input'] if q['status'] == 'pending']
    # Each maturity uses the term of its own product; the shorter one is excluded.
    assert calculated_terms(result, 'calculate_savings_maturity') == {36, 60}
    assert calculated_terms(result, 'calculate_savings_principal') == {36}


def test_exact_term_conversation_is_unchanged():
    _, result = converse('30만원씩 3년', 24, 36, 60)
    assert calculated_terms(result, 'calculate_savings_maturity') == {36}


@pytest.mark.parametrize('first_reply', ['잘 모르겠는데 뭐가 좋아요', '적당히요'])
def test_unread_reply_names_the_items_and_is_not_reported_as_saved(chat_client, monkeypatch, first_reply):  # noqa: F811
    pending = [{'id': f'q{i}', 'status': 'pending', 'target': 'supervisor', 'scenario_id': None,
                'question': '질문', 'fields': [field]}
               for i, field in enumerate(('monthly_contribution_krw', 'term_months'))]
    monkeypatch.setattr(chat_api, 'bind_authenticated_ports', lambda **kwargs: SupervisorPorts())
    monkeypatch.setattr(chat_api, 'invoke_consultation', lambda state, **kwargs: {
        **state, 'pending_input': pending, 'phase': 'waiting_for_user',
        'workflow_report': {'status': 'waiting_for_user', 'response': {'answer': '질문'}}})
    session_id = chat_client.post('/api/chat', json={'message': QUESTION}).json()['consultation_id']

    def answer(message):
        body = chat_client.post('/api/chat', json={
            'message': message, 'consultation_id': session_id, 'clarification_reply': True}).json()
        return body['response']['answer'], [f for q in body['pending_input'] for f in q['fields']]

    text, left = answer(first_reply)
    assert '확인하지 못했습니다' in text and '30만원' in text and '3년' in text
    assert left == ['monthly_contribution_krw', 'term_months']
    text, left = answer('30만원씩 2년에서 3년')
    assert '반영했습니다' in text and left == ['term_months']
    # Nothing new was read this time: do not claim the reply was applied.
    text, left = answer(first_reply)
    assert '확인하지 못했습니다' in text and '30만원' not in text and left == ['term_months']
