"""Offline bridge regressions: real wire Adapter, Supervisor and LangGraph.

Only the internal Profile implementation (DB/model) is substituted. These tests
must be executed against the reviewed repository with its existing dependencies.
"""
from copy import deepcopy
from datetime import date
from unittest.mock import Mock
from uuid import uuid4

import pytest

from agent.profile.result_validation import information_key
from agent.supervisor.services.chat_context import bind_chat_context
from agent.supervisor.services.ports import SupervisorPorts
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.testing.regression.test_semantic_integration import selector, savings_state
from agent.supervisor.testing.regression.test_template_runtime import no_llm, state
from agent.supervisor.engine.execution.prepared_resume import KEY, restore_selection
from agent.supervisor.context.clarification import resolve_validated_answers
from agent.supervisor.engine.contracts import SupervisorContractError


AS_OF = date(2026, 12, 16)
INCOME = 'financial_profile.monthly_net_income_krw'


class OfflineProfile:
    """A trusted internal result fixture; never replaces the real v1 adapters."""

    def __init__(self, owner):
        self.user_id = owner
        self.memory_service = None
        self.embedding_service = None
        self.scoped_model = None
        self.calls = []

    def prepare_context(self, request, *, prior_observations, answer_observations, **context):
        self.calls.append((deepcopy(request), deepcopy(prior_observations),
                           deepcopy(answer_observations), deepcopy(context)))
        known = {information_key(row): row for row in [*prior_observations, *answer_observations]}
        rows, missing, questions = [], [], []
        for req in request['information_requests']:
            field, scope = req['field'], req['scope']
            if information_key(req) in known:
                rows.append(deepcopy(known[information_key(req)]))
            elif field == INCOME and scope == {'scope_type': 'global'}:
                rows.append({'field': field, 'scope': scope, 'status': 'available',
                             'source': 'profile_db', 'value': 2500000})
            else:
                rows.append({'field': field, 'scope': scope, 'status': 'missing'})
                if req['requirement'] == 'required':
                    missing.append(deepcopy(req))
                    questions.append({'field': field, 'scope': scope, 'question': field + ' 값을 알려주세요.'})
        return {'status': 'waiting_for_user' if questions else 'ready',
                'resolved_information': rows, 'profile_updates': [],
                'missing_required_fields': missing, 'pending_questions': questions,
                'memory': {'retrieval_status': 'not_requested', 'retrieved_memories': []}}


def bind(s, *, owner=None, agent=None):
    owner = owner or uuid4()
    agent = agent or OfflineProfile(owner)
    factory = Mock(return_value=agent)
    old_memory = Mock(side_effect=AssertionError('Unexpected legacy memory call'))
    old_profile = Mock(side_effect=AssertionError('Unexpected legacy Profile call'))
    ports = bind_chat_context(SupervisorPorts(profile_agent=old_profile, retrieve_memory=old_memory),
                              authenticated_user_id=owner, state=s, as_of=AS_OF, agent_factory=factory)
    return ports, agent, factory, old_profile, old_memory


def supervisor(ports, choose):
    return Supervisor(no_llm, ports, adaptive=True, semantic_selector=choose, semantic_enabled=True)


def test_lazy_binding_and_identity():
    s = savings_state()
    ports, agent, factory, _, _ = bind(s)
    factory.assert_not_called()
    assert callable(ports.prepare_context)
    wrong = {'contract_version': 'profile.prepare_context.v1', 'operation': 'prepare_context',
             'consultation_id': s['consultation_id'], 'turn_id': 'different',
             'latest_user_message': s['messages'][-1]['content']}
    with pytest.raises(ValueError):
        ports.prepare_context(wrong)
    factory.assert_not_called()
    assert not agent.calls


def test_prebound_port_preserved():
    old = SupervisorPorts(prepare_context=lambda r: r)
    assert bind_chat_context(old, authenticated_user_id=uuid4(), state=savings_state()) is old


def test_actual_v1_adapter_to_native_plan():
    s = savings_state()
    old = deepcopy(s)
    ports, agent, factory, legacy_profile, legacy_memory = bind(s)
    choose, calls = selector('saving_recommendation')
    result = supervisor(ports, choose).run(s, use_graph=False)
    assert result.next_node == 'plan_validator'
    assert {t['agent'] for t in result.update['execution_plan']['tasks']} == {'product', 'fund'}
    assert result.update['financial_profile']['monthly_net_income_krw'] == 2500000
    assert s == old
    assert len(calls) == len(agent.calls) == 1
    factory.assert_called_once()
    legacy_profile.assert_not_called()
    legacy_memory.assert_not_called()
    request, known, _, context = agent.calls[0]
    assert context['turn_id'] == s['turn_id']
    assert context['consultation_id'] == s['consultation_id']
    assert any(r['field'] == 'monthly_contribution_krw' for r in request['information_requests'])
    assert any(r['field'] == 'term_months' and r['value'] == 24 for r in known)


def test_actual_graph_asks_then_resumes_without_reclassification():
    from agent.graph.workflow import build_workflow
    from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel

    s = state('저한테 맞는 적금 추천해줘')
    # A fresh request with missing intake fields (the genuine native templates).
    owner = uuid4()
    ports, agent, _, old_profile, old_memory = bind(s, owner=owner)
    choose, decisions = selector('saving_recommendation')
    g = build_workflow(supervisor_factory=lambda: supervisor(ports, choose),
                       agents={}, complete=True, advice_model=ReplayModel())
    first = g.invoke(s, config={'recursion_limit': 128})
    assert first['phase'] == 'waiting_for_user'
    assert first['workflow_report']['status'] == 'waiting_for_user'
    questions = [q for q in first['pending_input'] if q['status'] == 'pending']
    assert questions
    assert KEY in first['consultation_context']
    assert len(agent.calls) == len(decisions) == 1
    assert not first.get('execution_plan')
    values = {'monthly_contribution_krw': 500000, 'term_months': 24}
    answers = {q['id']: {f: values[f] for f in q['fields']} for q in questions}
    # Same server-owned consultation, new turn, validated answer payload.
    second = {**s, 'turn_id': 'test_turn_2', 'phase': 'waiting_for_user',
              'messages': [{'role': 'user', 'content': '추가 정보를 입력했습니다.'}],
              'pending_input': deepcopy(first['pending_input']),
              'consultation_context': deepcopy(first['consultation_context']),
              'intent': deepcopy(first.get('intent'))}
    second.update(resolve_validated_answers(second, answers))
    second_ports, _, _, old_profile2, old_memory2 = bind(second, owner=owner, agent=agent)
    second_supervisor = supervisor(second_ports, no_llm)
    # The same route is restored and enters the real native plan publication path.
    result = second_supervisor.run(second, use_graph=False)
    assert result.next_node == 'plan_validator'
    assert {t['agent'] for t in result.update['execution_plan']['tasks']} == {'product', 'fund'}
    assert len(agent.calls) == 2
    assert len(decisions) == 1
    assert any(r['field'] == 'term_months' and r['value'] == 24 for r in agent.calls[1][2])
    old_profile.assert_not_called()
    old_memory.assert_not_called()
    old_profile2.assert_not_called()
    old_memory2.assert_not_called()


def test_restoration_cannot_accept_other_consultation():
    s = savings_state()
    ports, _, _, _, _ = bind(s)
    sup = supervisor(ports, no_llm)
    s['phase'] = 'waiting_for_user'
    s['pending_input'] = [{'id': 'q', 'status': 'resolved', 'target': 'supervisor',
                           'scenario_id': None, 'answers': {'term_months': 24}}]
    s['consultation_context'][KEY] = {'version': 1, 'consultation_id': 'foreign'}
    with pytest.raises(SupervisorContractError):
        restore_selection(sup, s, s['consultation_context']['original_query'])


def test_labelled_plans_are_not_asked_again():
    """GRAPH-E2E-06: stated values of both plans must reach the Fund tasks."""
    s = state('저축안 A는 매달 10만원씩 12개월, 저축안 B는 매달 20만원씩 24개월 모으는 거야. '
              '이자는 빼고 원금만 비교해 줄래?')
    ports, agent, *_ = bind(s)
    choose, _ = selector('savings_plan_comparison')
    result = supervisor(ports, choose).run(s, use_graph=False)
    assert result.next_node == 'plan_validator'
    assert {t['agent'] for t in result.update['execution_plan']['tasks']} == {'fund'}
    facts = result.update['consultation_context']['facts']
    assert {k: v['value'] for k, v in facts.items() if k.startswith('scoped_savecmp_')} == {
        'scoped_savecmp_a_monthly_contribution_krw': 100000, 'scoped_savecmp_a_term_months': 12,
        'scoped_savecmp_b_monthly_contribution_krw': 200000, 'scoped_savecmp_b_term_months': 24}


def test_only_the_undecided_value_is_asked():
    """GRAPH-E2E-07: an open term must not discard the stated amount."""
    s = state('매달 30만원씩 넣을 적금을 추천해줘. 가입 기간은 아직 정하지 못했어.')
    ports, *_ = bind(s)
    choose, _ = selector('saving_recommendation')
    result = supervisor(ports, choose).run(s, use_graph=False)
    asked = [f for q in result.update['pending_input'] if q['status'] == 'pending' for f in q['fields']]
    assert asked == ['term_months']


def test_supplemented_value_reaches_the_plan_and_is_not_asked():
    s = state('6개월 예금 추천해줘. 별도로 굴릴 수 있는 700만원 중 비상금 200만원은 빼줘.')
    owner = uuid4()
    agent = OfflineProfile(owner)
    requests = []

    def assign(request):
        requests.append(request)
        slot, = request['slots']
        return {'assignments': [{'id': slot['id'], 'quote': '700만원'}]}

    agent.scoped_model = assign
    ports, *_ = bind(s, owner=owner, agent=agent)
    choose, _ = selector('deposit_allocation')
    result = supervisor(ports, choose).run(s, use_graph=False)
    assert len(requests) == 1
    assert result.next_node == 'plan_validator', result.update.get('pending_input')
    fact = result.update['consultation_context']['facts']['deposit_total_krw']
    assert fact['value'] == 7000000 and fact['quote'] == '700만원'
