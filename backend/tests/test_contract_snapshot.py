
import pytest
from uuid import uuid4
from unittest.mock import MagicMock, patch

from agent.profile.profile_db_service import ProfileDBService


@pytest.mark.postgres
def test_snapshot_missing_profile_does_not_save():
    session = MagicMock()
    session.execute.return_value.mappings.return_value.one_or_none.return_value = None

    context = MagicMock()
    context.__enter__.return_value = session
    context.__exit__.return_value = False

    with patch(
        "agent.profile.profile_db_service.SessionLocal",
        return_value=context,
    ):
        result = ProfileDBService(uuid4()).get_contract_snapshot()

    assert result["status"] == "unavailable"
    assert result["baseline_ref"] is None
    assert result["profile"] == {}

    # 프로필 행이 없으면 INSERT를 실행하지 않는다.
    assert session.execute.call_count == 1


def test_snapshot_rejects_unsupported_fields():
    service = ProfileDBService(uuid4())

    try:
        service.get_contract_snapshot(
            fields=["financial_profile.monthly_net_income_krw"]
        )
    except ValueError:
        pass
    else:
        raise AssertionError("계약 외 필드를 허용했습니다.")


@pytest.mark.postgres
def test_contract_facts_returns_saved_holding():
    user_id = uuid4()

    saved_snapshot = {
        "snapshot_data": {
            "holdings": [
                {
                    "holding_id": "holding_01",
                    "product_name": "기존 정기예금",
                    "balance_krw": 3000000,
                    "status": "active",
                }
            ],
            "liabilities": [],
            "policy_benefits": [],
        }
    }

    session = MagicMock()
    session.execute.return_value.mappings.return_value.one_or_none.return_value = saved_snapshot

    context = MagicMock()
    context.__enter__.return_value = session
    context.__exit__.return_value = False

    with patch(
        "agent.profile.profile_db_service.SessionLocal",
        return_value=context,
    ):
        result = ProfileDBService(user_id).get_contract_facts(
            baseline_ref=str(uuid4()),
            entity_refs=["holding_01"],
            fact_fields=["product_name", "balance_krw"],
        )

    assert result["status"] == "ok"
    assert len(result["facts"]) == 1
    assert result["facts"][0]["fields"] == {
        "product_name": "기존 정기예금",
        "balance_krw": 3000000,
    }


@pytest.mark.postgres
def test_contract_facts_unknown_snapshot_denied():
    session = MagicMock()
    session.execute.return_value.mappings.return_value.one_or_none.return_value = None

    context = MagicMock()
    context.__enter__.return_value = session
    context.__exit__.return_value = False

    with patch(
        "agent.profile.profile_db_service.SessionLocal",
        return_value=context,
    ):
        result = ProfileDBService(uuid4()).get_contract_facts(
            baseline_ref=str(uuid4()),
            entity_refs=["holding_01"],
            fact_fields=["balance_krw"],
        )

    assert result == {
        "status": "access_denied",
        "facts": [],
    }
