
import pytest
from uuid import uuid4
from unittest.mock import MagicMock, patch

from agent.profile.profile_db_service import ProfileDBService


def make_fake_session(values):
    """Return a mocked DB session with a fixed query result."""
    session = MagicMock()
    session.execute.return_value.mappings.return_value.one_or_none.return_value = values

    context = MagicMock()
    context.__enter__.return_value = session
    context.__exit__.return_value = False

    return context, session


@pytest.mark.postgres
def test_p01_holdings_liabilities_policy_benefits_read():
    user_id = uuid4()

    expected = {
        "holdings": [
            {
                "holding_id": "holding_01",
                "product_type": "deposit",
                "status": "active",
            }
        ],
        "liabilities": [
            {
                "liability_id": "loan_01",
                "liability_type": "credit_loan",
                "status": "active",
            }
        ],
        "policy_benefits": [
            {
                "enrollment_id": "policy_01",
                "status": "approved",
            }
        ],
    }

    fake_context, session = make_fake_session(expected)

    with patch(
        "agent.profile.profile_db_service.SessionLocal",
        return_value=fake_context,
    ):
        service = ProfileDBService(user_id)
        result = service.get_profile_fields([
            "financial_profile.holdings",
            "financial_profile.liabilities",
            "financial_profile.policy_benefits",
        ])

    assert result == {"financial_profile": expected}
    assert session.execute.call_count == 1


def test_p02_reject_unverified_user_id():
    import pytest

    with pytest.raises(ValueError):
        ProfileDBService("not-a-verified-uuid")


@pytest.mark.postgres
def test_p02_query_is_scoped_to_authenticated_user():
    user_id = uuid4()
    fake_context, session = make_fake_session(None)

    with patch(
        "agent.profile.profile_db_service.SessionLocal",
        return_value=fake_context,
    ):
        service = ProfileDBService(user_id)
        result = service.get_profile_fields([
            "financial_profile.holdings"
        ])

    assert result == {}

    statement = session.execute.call_args.args[0]

    compiled = statement.compile()
    assert user_id in compiled.params.values()


@pytest.mark.postgres
def test_p01_missing_profile_row_does_not_invent_data():
    user_id = uuid4()
    fake_context, _ = make_fake_session(None)

    with patch(
        "agent.profile.profile_db_service.SessionLocal",
        return_value=fake_context,
    ):
        result = ProfileDBService(user_id).get_profile_fields([
            "financial_profile.holdings",
            "financial_profile.liabilities",
        ])

    assert result == {}
