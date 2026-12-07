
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
