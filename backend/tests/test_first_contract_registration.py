"""A user without saved contracts registers the first one: propose, approve, store.

Real change reader, proposal, session inbox and approval service. By default the
tables are SQLite copies of the columns involved; with FIRST_CONTRACT_TEST_DSN
(an empty, disposable PostgreSQL database) the same cases run on JSONB rows with
the production request-table constraints.
"""
from contextlib import ExitStack
import os
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import (JSON, CheckConstraint, Column, DateTime, Index, Integer, MetaData, String, Table, Uuid,
                        create_engine, insert, select, update)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import sessionmaker

from agent.profile import profile_approval_service as approval
from agent.profile import profile_db_service
from agent.profile.explicit_registration import prepare_registration
from agent.supervisor.services.profile_read_adapter import build_profile_change_reader, build_profile_reader
from api.contract_suggestions import collect_suggestions, publish_suggestion, resolve_optional

SAVINGS = ('청포도 청년적금에 가입 중이야. 월 30만원, 연 4%, 2026-02-01 가입, 2028-02-01 만기야. '
           '프로필에 등록해줘')
LOAN = '푸른은행 희망전세대출 8000만원을 받았고 현재 상환 중입니다. 프로필에 등록해 주세요.'
POLICY = '청년내일저축계좌 지원금을 받고 있어요. 프로필에 등록해 주세요.'
CASES = [(SAVINGS, 'holdings'), (LOAN, 'liabilities'), (POLICY, 'policy_benefits')]


class Store:
    def __init__(self):
        dsn = os.getenv('FIRST_CONTRACT_TEST_DSN')
        self.engine = create_engine(dsn or 'sqlite://')
        json = JSONB(none_as_null=True) if dsn else JSON(none_as_null=True)
        md = MetaData()
        self.profiles = Table(
            'financial_profiles', md, Column('user_id', Uuid, primary_key=True),
            Column('version', Integer, nullable=False), Column('snapshot_at', DateTime(timezone=True)),
            Column('total_debt_krw', Integer),
            *(Column(name, json) for name in ('holdings', 'liabilities', 'policy_benefits')))
        self.requests = Table(
            'profile_change_requests', md, Column('change_id', Uuid, primary_key=True),
            Column('user_id', Uuid, nullable=False), Column('domain', String, nullable=False),
            Column('field_name', String, nullable=False), Column('operation', String, nullable=False),
            Column('proposed_value', json, nullable=False),
            Column('expected_version', Integer, CheckConstraint('expected_version >= 1'), nullable=False),
            Column('source_change_id', String), Column('status', String, nullable=False),
            Column('resolved_at', DateTime(timezone=True)))
        present = self.requests.c.source_change_id.is_not(None)
        Index('uq_source', self.requests.c.user_id, self.requests.c.source_change_id, unique=True,
              sqlite_where=present, postgresql_where=present)
        md.drop_all(self.engine)
        md.create_all(self.engine)
        self.owner = uuid4()
        self.session = SimpleNamespace(owner=str(self.owner), consultation_id='consultation-1')
        self.reader = build_profile_change_reader(object(), authenticated_user_id=self.owner)

    def add(self, version=1, **values):
        with self.engine.begin() as db:
            db.execute(insert(self.profiles).values(user_id=self.owner, version=version, **values))

    def row(self):
        with self.engine.connect() as db:
            return db.execute(select(self.profiles).where(self.profiles.c.user_id == self.owner)).mappings().one_or_none()

    def changes(self):
        with self.engine.connect() as db:
            return list(db.execute(select(self.requests)).mappings())

    def propose(self, text=SAVINGS, turn='turn-1'):
        status, proposal = prepare_registration(text, turn, 'consultation-1', self.reader)
        assert status == 'suggested', status
        assert publish_suggestion(self.session, proposal) == [proposal]
        return proposal

    def resolve(self, proposal, action='approve'):
        return resolve_optional(self.session, self.owner, proposal['suggestion_ref'], action)


@pytest.fixture
def store():
    made = Store()
    maker = sessionmaker(bind=made.engine)
    with ExitStack() as stack:
        stack.callback(made.engine.dispose)
        for target, name, value in (
            (approval, 'SessionLocal', maker), (profile_db_service, 'SessionLocal', maker),
            (approval, 'financial_profiles', lambda: made.profiles),
            (approval, 'basic_profiles', lambda: made.profiles),
            (approval, 'change_requests', lambda: made.requests),
        ):
            stack.enter_context(patch.object(target, name, value))
        stack.enter_context(patch.dict(profile_db_service.TABLES, {'financial_profile': lambda: made.profiles}))
        yield made


@pytest.mark.parametrize(('text', 'field'), CASES)
def test_first_contract_on_a_row_that_never_stored_one(store, text, field):
    store.add(version=4)
    proposal = store.propose(text)
    assert proposal['expected_version'] == 4 and 'initial_profile' not in proposal
    assert store.row()[field] is None and store.changes() == []  # nothing before approval

    receipt = store.resolve(proposal)
    assert receipt['status'] == 'approved' and receipt['new_version'] == 5
    row = store.row()
    assert len(row[field]) == 1 and row['version'] == 5
    # The other collections stay unknown; they were not reported as empty.
    assert all(row[other] is None for _, other in CASES if other != field)
    assert store.resolve(proposal) == receipt and len(store.row()[field]) == 1


@pytest.mark.parametrize(('text', 'field'), CASES)
def test_first_contract_without_a_profile_row(store, text, field):
    proposal = store.propose(text)
    assert proposal['initial_profile'] is True and proposal['expected_version'] == 1
    assert store.row() is None and store.changes() == []

    receipt = store.resolve(proposal)
    assert receipt['status'] == 'approved' and receipt['new_version'] == 1
    row = store.row()
    assert len(row[field]) == 1 and row['version'] == 1
    assert all(row[other] is None for _, other in CASES if other != field)
    # A retry in another worker finds the same stored request.
    from agent.profile.contract_registration import register_contract_suggestion
    again = register_contract_suggestion(store.owner, proposal)
    assert again['status'] == 'approved' and again['change_id'] == receipt['registered_change_id']
    assert len(store.changes()) == 1


def test_stated_terms_are_stored_and_the_next_contract_is_added(store):
    store.resolve(store.propose())
    first, = store.row()['holdings']
    assert first.pop('holding_id').startswith('holding_')
    assert first == {'product_name': '청포도 청년적금', 'product_type': 'savings', 'status': 'active',
                     'monthly_contribution_krw': 300000, 'annual_rate_pct': 4.0,
                     'opened_at': '2026-02-01', 'maturity_date': '2028-02-01'}
    assert prepare_registration(SAVINGS, 'turn-2', 'consultation-1', store.reader)[0] == 'duplicate_or_conflict'
    store.resolve(store.propose('푸른 정기예금에 100만원을 예치 중입니다. 프로필에 저장해 주세요.', 'turn-3'))
    assert [r['product_type'] for r in store.row()['holdings']] == ['savings', 'deposit']
    assert store.row()['version'] == 2


def test_rejection_creates_nothing(store):
    assert store.resolve(store.propose(), 'reject')['status'] == 'rejected'
    assert store.row() is None and store.changes() == []


@pytest.mark.parametrize('holdings', [None, [], [{'holding_id': 'h1', 'product_type': 'deposit',
                                                  'product_name': '다른 예금', 'status': 'active'}]])
def test_a_row_created_after_the_proposal_is_not_overwritten(store, holdings):
    proposal = store.propose()
    store.add(version=1, holdings=holdings)
    with pytest.raises(ValueError, match='PROFILE_VERSION_CONFLICT'):
        store.resolve(proposal)
    assert store.row()['holdings'] == holdings and store.changes() == []


def test_a_row_created_between_registration_and_approval_is_not_overwritten(store):
    from agent.profile.contract_registration import register_contract_suggestion
    change = register_contract_suggestion(store.owner, store.propose())['change_id']
    store.add(version=1, total_debt_krw=0)
    with pytest.raises(ValueError, match='already exists'):
        approval.ProfileApprovalService(store.owner).approve_change_request(change)
    assert store.row()['holdings'] is None


def test_a_changed_null_row_needs_a_new_proposal(store):
    store.add(version=1)
    proposal = store.propose()
    with store.engine.begin() as db:
        db.execute(update(store.profiles).values(version=2))
    with pytest.raises(ValueError, match='PROFILE_VERSION_CONFLICT'):
        store.resolve(proposal)
    assert store.row()['holdings'] is None


def test_an_update_never_starts_from_an_unsaved_collection(store):
    store.add(version=1)
    change = uuid4()
    with store.engine.begin() as db:
        db.execute(insert(store.requests).values(
            change_id=change, user_id=store.owner, domain='financial', field_name='holdings', operation='update',
            proposed_value={'holding_id': 'h1', 'monthly_contribution_krw': 1}, expected_version=1, status='pending'))
    with pytest.raises(ValueError, match='기존 계약 목록이 확인되지'):
        approval.ProfileApprovalService(store.owner).approve_change_request(str(change))


@pytest.mark.parametrize('has_row', [True, False])
def test_optional_suggestion_after_ordinary_advice(store, has_row):
    """The post-advice path reads through the Supervisor's own profile port."""
    from hashlib import sha256
    from agent.supervisor.tools.contract_intake import extract_report, profile_match
    if has_row:
        store.add(version=1)
        snapshot = {'status': 'ok', 'profile': {'financial_profile': {'holdings': None}},
                    'field_status': {'financial_profile.holdings': 'missing'}, 'baseline_ref': 'b1'}
    else:
        snapshot = {'status': 'unavailable', 'profile': {}, 'baseline_ref': None}
    service = SimpleNamespace(get_contract_snapshot=lambda fields: snapshot)
    text = '저는 푸른 적금에 가입해서 월 30만원씩 납입하고 있습니다.'
    report = extract_report(text, 'turn-1')
    report['profile_match'] = profile_match(report, build_profile_reader(service)(['financial_profile.holdings']))
    result = {'turn_id': 'turn-1', 'workflow_report': {'status': 'completed'},
              'consultation_context': {'reported_contracts_v2': {
                  'source_turn_id': 'turn-1', 'source_digest': sha256(text.encode()).hexdigest(), 'records': [report]}}}
    ports = SimpleNamespace(get_profile_change_snapshot=store.reader)
    proposal, = collect_suggestions(store.session, result, text, ports, None)
    assert store.resolve(proposal)['status'] == 'approved'
    assert [r['product_name'] for r in store.row()['holdings']] == ['푸른 적금']

    # A failed read is still not an empty profile.
    report['profile_match'] = profile_match(report, {'status': 'failed',
                                                     'field_status': {'financial_profile.holdings': 'failed'}})
    assert collect_suggestions(store.session, result, text, ports, None) == []
