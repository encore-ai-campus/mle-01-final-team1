from copy import deepcopy

import pytest

from agent.profile.supervisor_response_adapter import (
    convert_prepare_response,
)
from agent.supervisor.context.profile.profile_contract import (
    prepare_request,
    decode_response,
)
from agent.profile.supervisor_request_adapter import (
    convert_prepare_request,
)
from agent.supervisor.testing.regression.test_profile_prepare_contract import (
    request,
    Validator,
    SAVING,
)
from tests.test_supervisor_response_adapter import (
    execution,
)


def memory_execution(
    policy="required",
    optout="",
):
    original = request(
        "saving_recommendation",
        q="지난번 적금과 비교",
        reference="지난번 적금",
        policy=policy,
        optout=optout,
    )

    wire = prepare_request(original)

    _, data = execution(
        observations=[],
        income=3000000,
    )

    data["converted_request"] = (
        convert_prepare_request(wire)
    )

    return original, data


def context(
    retrieval="found",
    reference="unresolved",
):
    return {
        "scope": SAVING,
        "retrieval_status": retrieval,
        "reference_status": reference,
        "reference_summary": (
            "이전 적금 추천 결과"
            if reference == "resolved"
            else ""
        ),
        "items": [{
            "source_ref": "advice_01",
            "memory_type": "recommendation",
            "content": "이전 적금 추천 결과",
            "usage": "reference_only",
            "origin": "memory",
        }] if retrieval == "found" else [],
    }


def test_memory_context_forwarded():
    req, data = memory_execution()

    data["memory_context"] = [
        context()
    ]

    response = convert_prepare_response(data)

    assert response["memory_context"] == (
        data["memory_context"]
    )

    decoded = decode_response(
        req,
        response,
        Validator(),
    )

    assert decoded["memory"][SAVING][
        "retrieval_status"
    ] == "found"


def test_required_memory_unresolved():
    _, data = memory_execution()

    data["memory_context"] = [
        context()
    ]

    # Satisfy required information before testing memory readiness.
    for row in data["internal_result"]["resolved_information"]:
        if row["field"] in {
            "term_months",
            "monthly_contribution_krw",
        }:
            row["status"] = "available"
            row["value"] = (
                24 if row["field"] == "term_months"
                else 500000
            )
            row["source"] = "user_input"
            row["source_ref"] = data["converted_request"]["turn_id"]
            row["quote"] = "지난번 적금"
            row.pop("reason", None)

    data["internal_result"]["missing_required_fields"] = []
    data["internal_result"]["pending_questions"] = []
    data["internal_result"]["status"] = "ready"

    response = convert_prepare_response(data)

    assert response["status"] == "failed"


@pytest.mark.parametrize("status", [
    "failed",
    "no_match",
    "access_denied",
])
def test_empty_memory_context(status):
    req, data = memory_execution()

    data["memory_context"] = [
        context(retrieval=status)
    ]

    response = convert_prepare_response(data)

    decoded = decode_response(
        req,
        response,
        Validator(),
    )

    assert decoded["memory"][SAVING][
        "retrieval_status"
    ] == status


def test_memory_optout():
    req, data = memory_execution(
        optout="기억 쓰지 마",
    )

    data["memory_context"] = [
        context(retrieval="not_requested")
    ]

    response = convert_prepare_response(data)

    decoded = decode_response(
        req,
        response,
        Validator(),
    )

    assert decoded["memory"][SAVING][
        "items"
    ] == []


def test_missing_memory_scope_rejected():
    _, data = memory_execution()

    data["memory_context"] = []

    with pytest.raises(ValueError):
        convert_prepare_response(data)


def test_duplicate_memory_scope_rejected():
    _, data = memory_execution()

    data["memory_context"] = [
        context(),
        context(),
    ]

    with pytest.raises(ValueError):
        convert_prepare_response(data)


def test_unknown_memory_scope_rejected():
    _, data = memory_execution()

    row = context()
    row["scope"] = "template:unknown"

    data["memory_context"] = [row]

    with pytest.raises(ValueError):
        convert_prepare_response(data)


def test_input_not_mutated():
    _, data = memory_execution()

    data["memory_context"] = [
        context()
    ]

    original = deepcopy(data)

    convert_prepare_response(data)

    assert data == original
