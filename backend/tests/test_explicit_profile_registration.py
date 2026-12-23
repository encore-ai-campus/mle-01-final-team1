"""Explicit registration uses the production parser and approval contract.

No model, real database, or search call is needed for these regressions.
"""
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agent.profile.explicit_registration import (
    STATEMENT_FIELD, is_explicit_contract_request, normalize_statement_reply,
    prepare_registration, registration_report, single_statement_question,
    is_cancelled, is_profile_restatement,
)
from api.contract_suggestions import publish_suggestion, resolve_optional


SAVINGS = '저는 푸른 적금에 가입해서 월 30만원씩 납입하고 있습니다. 프로필에 등록해 주세요.'
DEPOSIT = '푸른 정기예금에 100만원을 예치 중입니다. 프로필에 저장해 주세요.'
LOAN = '푸른은행 희망전세대출 8000만원을 받았고 현재 상환 중입니다. 프로필에 등록해 주세요.'
POLICY = '청년내일저축계좌 지원금을 받고 있어요. 프로필에 등록해 주세요.'


def prepare(text=SAVINGS, *, field='holdings', records=None, version=3):
    calls = []
    snapshot = {'financial_profile': {field: records if records is not None else [], 'version': version}}

    def reader(fields):
        calls.append(fields)
        assert fields == ['financial_profile.' + field]
        return deepcopy(snapshot)

    status, proposal = prepare_registration(text, 'turn-1', 'consultation-1', reader)
    return status, proposal, calls


@pytest.mark.parametrize(('text', 'field', 'kind'), [
    (SAVINGS, 'holdings', 'savings'),
    (DEPOSIT, 'holdings', 'deposit'),
    (LOAN, 'liabilities', 'loan'),
    (POLICY, 'policy_benefits', 'policy'),
])
def test_named_ongoing_registration(text, field, kind):
    assert registration_report(text, 'turn-1')['product_type'] == kind
    status, proposal, calls = prepare(text, field=field)
    assert status == 'suggested'
    assert calls == [['financial_profile.' + field]]
    assert proposal['field'] == field and proposal['expected_version'] == 3
    assert proposal['requires_user_confirmation'] is True
    assert proposal['operation'] == 'create'
    assert not {'holding_id', 'liability_id', 'enrollment_id'} & set(proposal['proposed_value'])
    assert proposal['verification'] == 'user_reported_not_institution_verified'
    assert set(proposal['field_source_refs']) == set(proposal['proposed_value'])
    if kind == 'savings':
        assert proposal['proposed_value']['monthly_contribution_krw'] == 300000


@pytest.mark.parametrize('text', [
    '적금 추천해 줘',
    '만약 푸른 적금에 가입했다면 프로필에 저장해 줘',
    '푸른 적금 가입 예정이에요. 프로필에 저장해 줘',
    '푸른 적금에 가입 중이지만 저장하지 말아 주세요',
    '친구가 푸른 적금에 가입 중이에요. 프로필에 저장해 줘',
    '푸른 적금과 파란 적금을 비교하고 프로필에 저장해 줘',
    '푸른 적금에 가입 중이에요. 적금을 해지하고 저장해 줘',
])
def test_not_a_standalone_registration(text):
    assert not is_explicit_contract_request(text)
    assert registration_report(text, 'turn-1') is None


@pytest.mark.parametrize('text', [
    '적금 프로필에 저장해 줘',
    '푸른 적금에 가입했어요. 프로필에 저장해 줘',
    '푸른 적금에 가입 중이고, 파란 적금에 가입 중입니다. 프로필에 저장해 줘',
])
def test_incomplete_or_multiple_contracts_do_not_read(text):
    def fail_reader(_fields):
        pytest.fail('incomplete registration must not read a profile')
    assert prepare_registration(text, 'turn-1', 'consultation-1', fail_reader) == ('details_required', None)


def test_duplicate_or_conflicting_contract_not_added():
    existing = {'holding_id': 'holding_01', 'product_type': 'savings',
                'product_name': '푸른 적금', 'status': 'active', 'monthly_contribution_krw': 300000}
    assert prepare(records=[existing])[:2] == ('duplicate_or_conflict', None)
    assert prepare(records=[{**existing, 'monthly_contribution_krw': 900000}])[:2] == ('duplicate_or_conflict', None)


@pytest.mark.parametrize('snapshot', [
    {}, {'financial_profile': {'holdings': None, 'version': 3}},
    {'financial_profile': {'holdings': []}},
    {'financial_profile': {'holdings': [], 'version': 0}},
])
def test_missing_or_invalid_authoritative_snapshot(snapshot):
    assert prepare_registration(SAVINGS, 'turn-1', 'consultation-1', lambda _: snapshot) == ('unavailable', None)


def test_reader_failure_and_exhausted_budget():
    def fail_reader(_fields):
        raise ConnectionError('private service details')
    assert prepare_registration(SAVINGS, 'turn-1', 'consultation-1', fail_reader) == ('unavailable', None)
    budget = SimpleNamespace(remaining=lambda: 0)
    assert prepare_registration(SAVINGS, 'turn-1', 'consultation-1', fail_reader, budget=budget) == ('unavailable', None)


def test_existing_approval_store_reject_and_owner_guard():
    owner = uuid4()
    session = SimpleNamespace(owner=str(owner), consultation_id='consultation-1')
    status, proposal, _ = prepare()
    assert status == 'suggested'
    ref = proposal['suggestion_ref']
    assert publish_suggestion(session, proposal) == [proposal]
    assert publish_suggestion(session, proposal) == [proposal]

    def forbidden(*args, **kwargs):
        pytest.fail('no DB write before explicit approval')

    with pytest.raises(ValueError, match='OWNER_MISMATCH'):
        resolve_optional(session, uuid4(), ref, 'approve', register=forbidden, service_factory=forbidden)
    receipt = resolve_optional(session, owner, ref, 'reject', register=forbidden, service_factory=forbidden)
    assert receipt['status'] == 'rejected'
    assert resolve_optional(session, owner, ref, 'reject', register=forbidden, service_factory=forbidden) == receipt
    assert publish_suggestion(session, proposal) == []


def test_approval_reuses_existing_version_sealed_proposal_once():
    owner = uuid4()
    session = SimpleNamespace(owner=str(owner), consultation_id='consultation-1')
    status, proposal, _ = prepare()
    assert status == 'suggested'
    publish_suggestion(session, proposal)
    calls = []

    def register(user, sealed):
        assert user == owner and sealed == proposal
        calls.append('register')
        return {'change_id': 'db-change-1', 'status': 'pending'}

    class Approval:
        def __init__(self, *, authenticated_user_id):
            assert authenticated_user_id == owner

        def approve_change_request(self, change_id):
            assert change_id == 'db-change-1'
            calls.append('approve')
            return {'status': 'approved', 'new_version': 4}

    ref = proposal['suggestion_ref']
    assert calls == []
    receipt = resolve_optional(session, owner, ref, 'approve', register=register, service_factory=Approval)
    assert receipt['status'] == 'approved' and receipt['new_version'] == 4
    assert resolve_optional(session, owner, ref, 'approve', register=register, service_factory=Approval) == receipt
    assert calls == ['register', 'approve']


def test_restatement_exact_scope_and_cancellation():
    from agent.consultation.clarification import SYNTHETIC
    synthetic = next(iter(SYNTHETIC))
    q = {'id': 'q-1', 'target': 'supervisor', 'scenario_id': None,
         'fields': [STATEMENT_FIELD], 'status': 'pending'}
    answers = {'q-1': {STATEMENT_FIELD: SAVINGS}}
    assert single_statement_question([q]) == q
    assert normalize_statement_reply(synthetic, answers, [q]) == SAVINGS
    assert normalize_statement_reply(synthetic, {'other': answers['q-1']}, [q]) == synthetic
    assert normalize_statement_reply(synthetic, answers, [q, q]) == synthetic
    assert is_cancelled('취소해 주세요')
    assert not is_profile_restatement('네')
    assert not is_profile_restatement('30만원')
    assert is_profile_restatement(SAVINGS)


@pytest.fixture
def registration_client(monkeypatch):
    """Real API + production graph + strict Supervisor, fake authenticated read."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from agent.graph import runtime
    from agent.graph.execution_policy import get_budget
    from agent.graph.workflow import build_workflow
    from agent.supervisor import Supervisor, SupervisorPorts
    from api import chat as chat_api
    from api.consultation_sessions import ConsultationSessions

    owner = {'user_id': str(uuid4())}
    reads = []
    selections = []

    def reader(fields):
        reads.append(fields)
        assert fields == ['financial_profile.holdings']
        return {'financial_profile': {'holdings': [], 'version': 3}}

    def forbidden(*args, **kwargs):
        selections.append(True)
        raise AssertionError('exact registration must not use the semantic selector or planner')

    ports = SupervisorPorts(get_profile_change_snapshot=reader)
    graph = build_workflow(
        configured_supervisor_factory=lambda config: Supervisor(
            decide=forbidden, strict_runtime=True, semantic_selector=forbidden,
            ports=ports, budget=get_budget(config)),
        complete=True,
    )
    monkeypatch.setenv('APP_ENV', 'test')
    monkeypatch.setattr(runtime, 'get_langfuse_handler', lambda: None)
    monkeypatch.setattr(runtime, 'get_workflow', lambda: graph)
    monkeypatch.setattr(chat_api, 'sessions', ConsultationSessions())
    monkeypatch.setattr(chat_api, 'bind_authenticated_ports', lambda **_: ports)
    monkeypatch.setattr(chat_api, 'bind_chat_context', lambda ports, **_: ports)
    app = FastAPI()
    app.include_router(chat_api.router)
    app.dependency_overrides[chat_api.get_current_user] = lambda: owner
    with TestClient(app) as client:
        yield client, reads, selections, owner


def test_chat_registration_clarification_and_rejection(registration_client):
    from agent.consultation.clarification import STRUCTURED_MESSAGE
    client, reads, selections, _ = registration_client
    initial = client.post('/api/chat', json={'message': '적금 프로필에 저장해 줘'})
    assert initial.status_code == 200
    pending = initial.json()
    assert pending['status'] == 'waiting_for_user', pending
    assert pending['error_code'] is None
    assert not reads and not selections
    q = pending['pending_input'][0]
    assert q['fields'] == [STATEMENT_FIELD]
    ready = client.post('/api/chat', json={
        'message': STRUCTURED_MESSAGE,
        'consultation_id': pending['consultation_id'],
        'clarification_reply': True,
        'answers': {q['id']: {STATEMENT_FIELD: SAVINGS}},
    })
    assert ready.status_code == 200
    result = ready.json()
    assert result['status'] == 'waiting_for_user', result
    assert result['error_code'] is None and result['final_advice'] is None
    assert not result['pending_input'] and not result['basic_profile_changes'] and not result['financial_profile_changes']
    assert reads == [['financial_profile.holdings']] and not selections
    proposal, = result['profile_registration_suggestions']
    assert proposal['expected_version'] == 3 and proposal['requires_user_confirmation']
    response = client.post('/api/chat/approval', json={
        'consultation_id': result['consultation_id'], 'change_id': proposal['suggestion_ref'], 'action': 'reject',
    })
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'rejected'


def test_chat_direct_registration_no_phantom_question(registration_client):
    from api import chat as chat_api
    client, reads, selections, owner = registration_client
    response = client.post('/api/chat', json={'message': SAVINGS})
    assert response.status_code == 200
    result = response.json()
    assert result['status'] == 'waiting_for_user', result
    assert len(result['profile_registration_suggestions']) == 1
    assert not result['pending_input'] and not selections
    assert reads == [['financial_profile.holdings']]
    with chat_api.sessions.checkout(owner['user_id'], result['consultation_id']) as session:
        assert not session.continuation
