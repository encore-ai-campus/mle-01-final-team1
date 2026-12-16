from datetime import date
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.profile.context_service import (
    run_prepare_context,
    collect_profile_updates,
)


OWNER = uuid4()
AS_OF = date(2026, 12, 16)

INCOME = "financial_profile.monthly_net_income_krw"
DEBT = "financial_profile.monthly_debt_payment_krw"

GLOBAL = {"scope_type": "global"}


def request(**kwargs):
    return {
        "operation": "prepare_context",
        "consultation_purpose": "저축 상담",
        "information_requests": [{
            "field": INCOME,
            "requirement": "required",
            "scope": GLOBAL.copy(),
        }],
        "memory_policy": "none",
        **kwargs,
    }


def observation(
    field=INCOME,
    value=3000000,
    source="profile_db",
):
    return {
        "field": field,
        "scope": GLOBAL.copy(),
        "status": "available",
        "value": value,
        "source": source,
    }


def candidate():
    return {
        "status": "profile_candidate",
        "reason": "actual_self_reported_information",
        "information": {
            "field": INCOME,
            "status": "extracted",
            "value": 3000000,
            "quote": "세후 월급 300만원",
            "method": "rule",
            "subject": "self",
            "context": "actual",
            "assertion": "statement",
            "turn_id": "turn_01",
        },
    }


@pytest.fixture
def service():
    service = MagicMock()

    service.user_id = OWNER

    service.process.return_value = {
        "status": "not_saved",
        "save_result": None,
        "persistence": {
            "candidates": [candidate()],
            "observations": [
                observation(value=2500000),
            ],
            "decisions": [],
        },
    }

    service.profile_db.get_profile_fields.return_value = {
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
            "monthly_debt_payment_krw": 0,
        },
    }

    return service


@pytest.fixture
def memory():
    return MagicMock()


def run(service, memory, req=None, **kwargs):
    return run_prepare_context(
        request() if req is None else req,
        **{
            "user_text": "세후 월급 300만원입니다.",
            "turn_id": "turn_01",
            "consultation_id": "consultation_01",
            "authenticated_user_id": OWNER,
            "persistence_service": service,
            "memory_service": memory,
            "classification_model": MagicMock(),
            "as_of": AS_OF,
            **kwargs,
        }
    )


def test_context_ready(service, memory):
    result = run(service, memory)

    assert result["status"] == "ready"
    assert result["resolved_information"][0]["value"] == 3000000


def test_process_called_once(service, memory):
    run(service, memory)

    service.process.assert_called_once()


def test_save_disabled(service, memory):
    run(service, memory)

    assert service.process.call_args.kwargs["allow_save"] is False


def test_existing_db_read_reused(service, memory):
    run(service, memory)

    service.profile_db.get_profile_fields.assert_not_called()


def test_missing_field_loaded(service, memory):
    req = request()

    req["information_requests"].append({
        "field": DEBT,
        "requirement": "required",
        "scope": GLOBAL.copy(),
    })

    result = run(service, memory, req)

    assert result["status"] == "ready"

    service.profile_db.get_profile_fields.assert_called_once_with(
        [DEBT]
    )


def test_memory_not_requested(service, memory):
    result = run(service, memory)

    assert result["memory"]["retrieval_status"] == "not_requested"

    memory.search_consultation_memories.assert_not_called()


def test_owner_mismatch(service, memory):
    with pytest.raises(ValueError):
        run(
            service,
            memory,
            authenticated_user_id=uuid4(),
        )

    service.process.assert_not_called()


def test_invalid_owner_type(service, memory):
    with pytest.raises(ValueError):
        run(
            service,
            memory,
            authenticated_user_id=str(OWNER),
        )

    service.process.assert_not_called()


def test_answer_observation_reused(service, memory):
    req = request(information_requests=[{
        "field": DEBT,
        "requirement": "required",
        "scope": GLOBAL.copy(),
    }])

    result = run(
        service,
        memory,
        req,
        answer_observations=[
            observation(
                field=DEBT,
                value=0,
                source="user_input",
            )
        ],
    )

    assert result["resolved_information"][0]["value"] == 0

    service.profile_db.get_profile_fields.assert_not_called()


def test_other_consultation_rejected(service, memory):
    item = observation()

    item["scope"] = {
        "scope_type": "consultation",
        "scope_id": "other_consultation",
    }

    with pytest.raises(ValueError):
        run(
            service,
            memory,
            prior_observations=[item],
        )

    service.process.assert_not_called()


def test_unsaved_profile_not_reported(service, memory):
    result = run(service, memory)

    assert result["profile_updates"] == []


@pytest.mark.parametrize("status", [
    "not_saved",
    "failed",
])
def test_no_success_receipt(status):
    assert collect_profile_updates({
        "status": status,
        "save_result": None,
    }) == []


@pytest.mark.parametrize("status", [
    "saved",
    "updated",
    "unchanged",
])
def test_valid_save_receipt(status):
    item = {
        "field": INCOME,
        "status": status,
        "value": 3000000,
    }

    if status == "updated":
        item["previous_value"] = 2500000

    overall = (
        "unchanged" if status == "unchanged"
        else "saved"
    )

    result = collect_profile_updates({
        "status": overall,
        "save_result": {
            "status": overall,
            "fields": [item],
        },
    })

    assert result == [item]


def test_missing_save_receipt():
    with pytest.raises(ValueError):
        collect_profile_updates({
            "status": "saved",
            "save_result": None,
        })


def test_save_status_mismatch():
    with pytest.raises(ValueError):
        collect_profile_updates({
            "status": "saved",
            "save_result": {
                "status": "unchanged",
                "fields": [],
            },
        })
