
from uuid import uuid4
from unittest.mock import MagicMock, patch

import pytest

from agent.profile.profile_approval_service import ProfileApprovalService


def test_reject_invalid_user_id():
    with pytest.raises(ValueError):
        ProfileApprovalService("invalid-user")


def test_reject_invalid_income():
    service = ProfileApprovalService(uuid4())

    with pytest.raises(ValueError):
        service.create_change_request(
            field="monthly_net_income_krw",
            value=-100000,
            expected_version=1,
        )


@pytest.mark.parametrize("field", [
    "monthly_living_expenses_krw",
    "total_assets_krw",
    "available_assets_krw",
    "total_debt_krw",
    "monthly_debt_payment_krw",
])
def test_financial_amounts_are_editable_fields(field):
    from api.profile import ChangeRequestBody

    request = ChangeRequestBody(field=field, value=100000, expected_version=1)
    assert request.field == field
    assert field in ProfileApprovalService.ALLOWED_FIELDS


def test_reject_invalid_version():
    service = ProfileApprovalService(uuid4())

    with pytest.raises(ValueError):
        service.create_change_request(
            field="monthly_net_income_krw",
            value=3000000,
            expected_version=0,
        )


def test_reject_invalid_approval_id():
    service = ProfileApprovalService(uuid4())

    with pytest.raises(ValueError):
        service.approve_change_request("invalid-id")


@pytest.mark.postgres
def test_reject_already_approved_request():
    service = ProfileApprovalService(uuid4())

    session = MagicMock()
    session.execute.return_value.mappings.return_value.one_or_none.return_value = {
        "status": "approved",
        "field_name": "monthly_net_income_krw",
        "proposed_value": 3000000,
        "expected_version": 1,
        "domain": "financial",
    }

    context = MagicMock()
    context.__enter__.return_value = session

    with patch(
        "agent.profile.profile_approval_service.SessionLocal.begin",
        return_value=context,
    ):
        with pytest.raises(ValueError, match="이미 처리된"):
            service.approve_change_request(str(uuid4()))

    # 승인된 요청은 실제 프로필 수정까지 진행하지 않는다.
    assert session.execute.call_count == 1


def test_consultation_save_checks_displayed_value_and_commits(monkeypatch):
    from sqlalchemy import Column, DateTime, Integer, JSON, MetaData, String, Table, Uuid, create_engine, select
    from sqlalchemy.orm import sessionmaker
    from agent.profile import profile_approval_service as module

    engine = create_engine("sqlite://")
    schema = MetaData()
    profiles = Table(
        "profiles", schema, Column("user_id", Uuid, primary_key=True),
        Column("monthly_net_income_krw", Integer), Column("version", Integer),
        Column("snapshot_at", DateTime),
    )
    changes = Table(
        "changes", schema, Column("change_id", Uuid, primary_key=True),
        Column("user_id", Uuid), Column("domain", String), Column("field_name", String),
        Column("operation", String), Column("proposed_value", JSON), Column("expected_version", Integer),
        Column("status", String), Column("resolved_at", DateTime), Column("source_change_id", String),
    )
    schema.create_all(engine)
    monkeypatch.setattr(module, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(module, "basic_profiles", lambda: profiles)
    monkeypatch.setattr(module, "financial_profiles", lambda: profiles)
    monkeypatch.setattr(module, "change_requests", lambda: changes)
    owner = uuid4()
    with engine.begin() as conn:
        conn.execute(profiles.insert().values(user_id=owner, monthly_net_income_krw=2500000, version=2))

    service = module.ProfileApprovalService(owner)
    candidate = {"field": "monthly_net_income_krw", "approval_supported": True,
                 "expected_value": 2000000, "value": 3000000}
    with pytest.raises(ValueError, match="이후 프로필 값이 변경"):
        service.approve_confirmed_profile_fields([candidate])
    with engine.connect() as conn:
        assert conn.scalar(select(profiles.c.monthly_net_income_krw)) == 2500000
        assert conn.execute(select(changes)).first() is None

    receipt = service.approve_confirmed_profile_fields([{**candidate, "expected_value": 2500000}])
    assert receipt["status"] == "approved"
    with engine.connect() as conn:
        assert conn.execute(select(profiles.c.monthly_net_income_krw, profiles.c.version)).one() == (3000000, 3)
        assert conn.scalar(select(changes.c.status)) == "approved"
