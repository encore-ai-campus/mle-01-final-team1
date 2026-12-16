from copy import deepcopy

import pytest

from agent.profile.supervisor_request_adapter import (
    convert_scope,
    convert_prepare_request,
)

from agent.supervisor.context.profile.profile_contract import (
    prepare_request,
)

from agent.supervisor.testing.regression.test_profile_prepare_contract import (
    request,
    SAVING,
    DEPOSIT,
    INCOME,
)


def wire(*templates, **kwargs):
    return prepare_request(
        request(*templates, **kwargs)
    )


def test_global_scope():
    assert convert_scope("authenticated_profile") == {
        "scope_type": "global",
    }


def test_template_scope():
    assert convert_scope(SAVING) == {
        "scope_type": "task",
        "scope_id": "saving_recommendation",
    }


@pytest.mark.parametrize("scope", [
    None,
    "",
    "global",
    "template:",
    "scenario:01",
])
def test_unsupported_scope(scope):
    with pytest.raises(ValueError):
        convert_scope(scope)


def test_convert_real_supervisor_request():
    result = convert_prepare_request(
        wire("saving_recommendation")
    )

    fields = result["internal_request"][
        "information_requests"
    ]

    assert len(fields) == 3

    assert any(
        row["field"] == INCOME
        and row["requirement"] == "optional"
        and row["scope"] == {"scope_type": "global"}
        for row in fields
    )


def test_distinct_template_fields_preserved():
    result = convert_prepare_request(
        wire(
            "saving_recommendation",
            "deposit_allocation",
        )
    )

    terms = [
        row
        for row in result["internal_request"][
            "information_requests"
        ]
        if row["field"] == "term_months"
    ]

    assert len(terms) == 2

    assert {
        row["scope"]["scope_id"]
        for row in terms
    } == {
        "saving_recommendation",
        "deposit_allocation",
    }


def test_shared_profile_field_deduplicated():
    result = convert_prepare_request(
        wire(
            "saving_recommendation",
            "policy_eligibility",
        )
    )

    fields = result["internal_request"][
        "information_requests"
    ]

    assert sum(
        row["field"] == INCOME
        for row in fields
    ) == 1


def test_request_identity_preserved():
    req = wire("saving_recommendation")
    result = convert_prepare_request(req)

    for field in (
        "request_id",
        "consultation_id",
        "turn_id",
    ):
        assert result[field] == req[field]


def test_memory_policy_preserved_without_execution():
    req = wire(
        "saving_recommendation",
        q="지난번 적금과 비교",
        reference="지난번 적금",
        policy="required",
    )

    result = convert_prepare_request(req)

    assert result["memory_policy"] == "required"
    assert result["memory_scopes"] == req["memory_scopes"]
    assert result["internal_request"]["memory_policy"] == "none"


def test_memory_optout_preserved():
    req = wire(
        "saving_recommendation",
        q="지난번 적금은 기억 쓰지 마",
        reference="지난번 적금",
        policy="required",
        optout="기억 쓰지 마",
    )

    result = convert_prepare_request(req)

    assert result["allow_long_term_memory"] is False


def test_conditional_evidence_deferred():
    req = wire("saving_recommendation")

    req["conditional_fields"] = [{
        "field": "interest_rate",
        "scope": SAVING,
        "stage": "evidence",
        "source": "catalog",
    }]

    result = convert_prepare_request(req)

    assert result["deferred_requirements"] == (
        req["conditional_fields"]
    )

    assert not any(
        row["field"] == "interest_rate"
        for row in result["internal_request"][
            "information_requests"
        ]
    )


def test_invalid_contract_version():
    req = wire("saving_recommendation")
    req["contract_version"] = "unknown"

    with pytest.raises(ValueError):
        convert_prepare_request(req)


def test_duplicate_scoped_field_rejected():
    req = wire("saving_recommendation")

    req["required_fields"].append(
        deepcopy(req["required_fields"][0])
    )

    with pytest.raises(ValueError):
        convert_prepare_request(req)


def test_unknown_template_rejected():
    req = wire("saving_recommendation")

    req["required_fields"][0]["scope"] = "template:unknown"

    with pytest.raises(ValueError):
        convert_prepare_request(req)


def test_input_not_mutated():
    req = wire("saving_recommendation")
    original = deepcopy(req)

    convert_prepare_request(req)

    assert req == original


def test_known_information_preserved():
    req = wire("saving_recommendation")

    req["known_information"] = [{
        "scope": SAVING,
        "field": "term_months",
        "value": 24,
        "source": "validated_session",
        "source_ref": "turn_01",
    }]

    result = convert_prepare_request(req)

    assert result["known_information"] == (
        req["known_information"]
    )


def test_validated_answers_preserved():
    req = wire("saving_recommendation")

    req["validated_answers"] = [{
        "scope": SAVING,
        "field": "term_months",
        "value": 24,
        "question_id": "question_01",
    }]

    result = convert_prepare_request(req)

    assert result["validated_answers"] == (
        req["validated_answers"]
    )
