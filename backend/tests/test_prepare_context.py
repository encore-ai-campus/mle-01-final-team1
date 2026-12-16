from datetime import date
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from agent.profile.prepare_context import (
    prepare_context,
)


OWNER = str(uuid4())
AS_OF = date(2026, 12, 16)

GLOBAL = {"scope_type": "global"}

INCOME = "financial_profile.monthly_net_income_krw"
DEBT = "financial_profile.monthly_debt_payment_krw"


def information_request(field=INCOME, **kwargs):
    return {
        "field": field,
        "requirement": "required",
        "scope": GLOBAL.copy(),
        **kwargs,
    }


def request(**kwargs):
    return {
        "operation": "prepare_context",
        "consultation_purpose": "Savings consultation",
        "information_requests": [
            information_request(),
        ],
        "memory_policy": "none",
        **kwargs,
    }


def observation(field=INCOME, value=3000000):
    return {
        "field": field,
        "scope": GLOBAL.copy(),
        "status": "available",
        "value": value,
        "source": "user_input",
    }


@pytest.fixture
def reader():
    return MagicMock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
            "monthly_debt_payment_krw": 0,
        },
        "basic_profile": {
            "has_regular_income": False,
        },
    })


@pytest.fixture
def memory_service():
    return MagicMock()


def prepare(reader, memory_service, req=None, **kwargs):
    return prepare_context(
        request() if req is None else req,
        **{
            "observations": [],
            "get_profile_fields": reader,
            "memory_service": memory_service,
            "authenticated_user_id": OWNER,
            "as_of": AS_OF,
            **kwargs,
        }
    )


def test_ready_context(reader, memory_service):
    result = prepare(reader, memory_service)

    assert result["status"] == "ready"
    assert result["resolved_information"][0]["value"] == 2500000
    assert result["pending_questions"] == []


def test_existing_information_reused(reader, memory_service):
    result = prepare(
        reader,
        memory_service,
        observations=[observation()],
    )

    assert result["status"] == "ready"
    assert result["resolved_information"][0]["value"] == 3000000

    reader.assert_not_called()


def test_memory_not_requested(reader, memory_service):
    result = prepare(reader, memory_service)

    assert result["memory"]["retrieval_status"] == "not_requested"

    memory_service.search_consultation_memories.assert_not_called()


def test_missing_required_information(reader, memory_service):
    reader.return_value = {
        "financial_profile": {
            "monthly_net_income_krw": None,
        },
    }

    result = prepare(reader, memory_service)

    assert result["status"] == "waiting_for_user"
    assert len(result["missing_required_fields"]) == 1
    assert len(result["pending_questions"]) == 1


def test_optional_information_missing(reader, memory_service):
    reader.return_value = {
        "financial_profile": {
            "monthly_net_income_krw": None,
        },
    }

    req = request(information_requests=[
        information_request(requirement="optional"),
    ])

    result = prepare(reader, memory_service, req)

    assert result["status"] == "ready"
    assert result["pending_questions"] == []


def test_declined_information(reader, memory_service):
    item = {
        "field": INCOME,
        "scope": GLOBAL.copy(),
        "status": "declined",
        "source": "user_input",
    }

    result = prepare(
        reader,
        memory_service,
        observations=[item],
    )

    assert result["status"] == "failed"
    assert result["pending_questions"] == []

    reader.assert_not_called()


def test_database_failure(reader, memory_service):
    reader.side_effect = RuntimeError()

    result = prepare(reader, memory_service)

    assert result["status"] == "failed"
    assert result["pending_questions"] == []


def test_conditional_information_not_required(
    reader, memory_service
):
    req = request(information_requests=[
        information_request(
            requirement="conditional",
            condition={
                "field": "basic_profile.has_regular_income",
                "operator": "equals",
                "value": True,
            },
        ),
    ])

    result = prepare(reader, memory_service, req)

    assert result["status"] == "ready"

    item = next(
        item for item in result["resolved_information"]
        if item["field"] == INCOME
    )

    assert item["status"] == "not_applicable"


def test_zero_value_preserved(reader, memory_service):
    req = request(information_requests=[
        information_request(DEBT),
    ])

    result = prepare(reader, memory_service, req)

    assert result["status"] == "ready"
    assert result["resolved_information"][0]["value"] == 0


@pytest.mark.parametrize("memory_status", [
    "no_match",
    "failed",
    "access_denied",
])
def test_optional_memory_unavailable(
    reader, memory_service, memory_status
):
    req = request(
        memory_policy="if_relevant",
        memory_purpose="Previous savings consultation",
    )

    with patch(
        "agent.profile.prepare_context.retrieve_consultation_memory",
        return_value={
            "retrieval_status": memory_status,
            "retrieved_memories": [],
        },
    ):
        result = prepare(reader, memory_service, req)

    assert result["status"] == "ready"
    assert result["memory"]["retrieval_status"] == memory_status


@pytest.mark.parametrize("memory_status", [
    "no_match",
    "failed",
    "access_denied",
])
def test_required_memory_unavailable(
    reader, memory_service, memory_status
):
    req = request(
        memory_policy="required",
        memory_purpose="Previous recommendation",
    )

    with patch(
        "agent.profile.prepare_context.retrieve_consultation_memory",
        return_value={
            "retrieval_status": memory_status,
            "retrieved_memories": [],
        },
    ):
        result = prepare(reader, memory_service, req)

    assert result["status"] == "failed"
    assert result["memory"]["retrieval_status"] == memory_status


def test_required_memory_found(reader, memory_service):
    req = request(
        memory_policy="required",
        memory_purpose="Previous recommendation",
    )

    with patch(
        "agent.profile.prepare_context.retrieve_consultation_memory",
        return_value={
            "retrieval_status": "found",
            "retrieved_memories": [{
                "memory_id": "memory_01",
                "memory_type": "recommendation",
                "content": "Previous savings recommendation",
                "source_ref": "advice_01",
            }],
        },
    ) as retrieve:
        result = prepare(reader, memory_service, req)

    assert result["status"] == "ready"
    assert result["memory"]["retrieval_status"] == "found"

    retrieve.assert_called_once()


def test_profile_updates_preserved(reader, memory_service):
    updates = [{
        "field": INCOME,
        "status": "saved",
        "value": 3000000,
    }]

    result = prepare(
        reader,
        memory_service,
        observations=[observation()],
        profile_updates=updates,
    )

    assert result["profile_updates"] == updates


def test_empty_information_requests(reader, memory_service):
    result = prepare(
        reader,
        memory_service,
        request(information_requests=[]),
    )

    assert result["status"] == "ready"
    assert result["resolved_information"] == []

    reader.assert_not_called()
