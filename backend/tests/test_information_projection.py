from copy import deepcopy

import pytest

from agent.profile.information_projection import (
    project_information,
)


def candidate(
    status="profile_candidate",
    context="actual",
    **kwargs,
):
    return {
        "status": status,
        "reason": "test_reason",
        "information": {
            "field": "financial_profile.monthly_net_income_krw",
            "status": "extracted",
            "value": 3000000,
            "quote": "세후 월급 300만원",
            "method": "rule",
            "subject": "self",
            "context": context,
            "assertion": "statement",
            "turn_id": "turn_01",
            **kwargs,
        },
    }


def project(*items):
    return project_information(
        list(items),
        turn_id="turn_01",
        consultation_id="consultation_01",
    )


def test_actual_information():
    result = project(candidate())

    assert len(result) == 1
    assert result[0]["status"] == "available"
    assert result[0]["value"] == 3000000
    assert result[0]["source"] == "user_input"
    assert result[0]["scope"] == {
        "scope_type": "global",
    }


def test_consultation_information():
    result = project(candidate(
        status="consultation_only",
        context="consultation",
    ))

    assert result[0]["scope"] == {
        "scope_type": "consultation",
        "scope_id": "consultation_01",
    }


def test_temporary_information():
    result = project(candidate(
        status="temporary_only",
        context="hypothetical",
        scope={
            "scope_type": "scenario",
            "scope_id": "scenario_01",
        },
    ))

    assert result[0]["source"] == "temporary_scenario"
    assert result[0]["scope"]["scope_id"] == "scenario_01"


def test_temporary_without_scope():
    assert project(candidate(
        status="temporary_only",
        context="hypothetical",
    )) == []


def test_temporary_global_scope_excluded():
    assert project(candidate(
        status="temporary_only",
        context="hypothetical",
        scope={"scope_type": "global"},
    )) == []


def test_other_subject_excluded():
    assert project(candidate(subject="other")) == []


def test_unknown_subject_excluded():
    assert project(candidate(subject="unknown")) == []


def test_ignored_information():
    assert project(candidate(status="ignored")) == []


@pytest.mark.parametrize("assertion", [
    "question",
    "negation",
])
def test_non_asserted_information(assertion):
    assert project(candidate(assertion=assertion)) == []


def test_unknown_context_excluded():
    assert project(candidate(context="unknown")) == []


def test_ambiguous_information():
    item = candidate(status="needs_clarification")
    item["information"]["status"] = "ambiguous"

    result = project(item)

    assert result[0]["status"] == "ambiguous"
    assert "value" not in result[0]


def test_invalid_information():
    item = candidate(status="needs_clarification")
    item["information"]["status"] = "invalid"

    result = project(item)

    assert result[0]["status"] == "invalid"
    assert "value" not in result[0]


def test_zero_value_preserved():
    result = project(candidate(value=0))

    assert result[0]["value"] == 0
    assert result[0]["status"] == "available"


def test_false_value_preserved():
    result = project(candidate(
        field="basic_profile.owns_home",
        value=False,
    ))

    assert result[0]["value"] is False


def test_turn_mismatch():
    with pytest.raises(ValueError):
        project(candidate(turn_id="another_turn"))


def test_consultation_scope_mismatch():
    with pytest.raises(ValueError):
        project(candidate(
            status="consultation_only",
            context="consultation",
            scope={
                "scope_type": "consultation",
                "scope_id": "another_consultation",
            },
        ))


def test_actual_scope_mismatch():
    with pytest.raises(ValueError):
        project(candidate(
            scope={
                "scope_type": "scenario",
                "scope_id": "scenario_01",
            },
        ))


def test_field_normalization():
    result = project(candidate(
        field="monthly_net_income_krw",
    ))

    assert result[0]["field"] == (
        "financial_profile.monthly_net_income_krw"
    )


def test_empty_candidates():
    assert project() == []


def test_input_not_mutated():
    item = candidate()
    original = deepcopy(item)

    project(item)

    assert item == original
