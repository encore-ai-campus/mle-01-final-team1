from copy import deepcopy

import pytest

from agent.profile.information_projection import (
    project_information,
)
from agent.profile.information_priority import (
    resolve_information_priority,
)
from agent.profile.result_validation import (
    validate_information_result,
)
from agent.profile.contract_validation import (
    ProfileContractError,
)


def candidate(**kwargs):
    return {
        "status": "profile_candidate",
        "reason": "actual_self_reported_information",
        "information": {
            "field": "financial_profile.monthly_net_income_krw",
            "status": "extracted",
            "value": 3000000,
            "quote": "세후 월급 300만원",
            "method": "rule",
            "subject": "self",
            "context": "actual",
            "assertion": "statement",
            "turn_id": "turn_01",
            **kwargs,
        },
    }


def project(item):
    return project_information(
        [item],
        turn_id="turn_01",
        consultation_id="consultation_01",
    )


def observation():
    return project(candidate())[0]


def test_quote_preserved():
    assert observation()["quote"] == "세후 월급 300만원"


def test_source_reference_preserved():
    assert observation()["source_ref"] == "turn_01"


def test_original_source_preserved():
    assert observation()["source"] == "user_input"


def test_legacy_information_remains_valid():
    item = observation()

    item.pop("quote")
    item.pop("source_ref")

    validate_information_result(item)


@pytest.mark.parametrize("quote", [
    "",
    "   ",
    None,
    123,
    "a" * 501,
])
def test_invalid_quote_rejected(quote):
    with pytest.raises(ValueError):
        project(candidate(quote=quote))


def test_unresolved_candidate_has_no_verified_quote():
    item = candidate()
    item["status"] = "needs_clarification"

    result = project(item)[0]

    assert result["status"] == "ambiguous"
    assert "quote" not in result
    assert "source_ref" not in result


def test_quote_requires_reference():
    item = observation()
    item.pop("source_ref")

    with pytest.raises(ProfileContractError):
        validate_information_result(item)


def test_reference_requires_source():
    item = observation()
    item.pop("source")
    item.pop("quote")

    with pytest.raises(ProfileContractError):
        validate_information_result(item)


def test_priority_preserves_selected_provenance():
    current = observation()

    previous = {
        "field": current["field"],
        "scope": current["scope"],
        "status": "available",
        "value": 2500000,
        "source": "profile_db",
    }

    result = resolve_information_priority([
        previous,
        current,
    ])

    assert len(result) == 1
    assert result[0] == current


def test_conflicting_values_do_not_keep_verified_quote():
    first = observation()
    second = deepcopy(first)

    second["value"] = 4000000
    second["quote"] = "세후 월급 400만원"

    result = resolve_information_priority([
        first,
        second,
    ])

    assert result[0]["status"] == "ambiguous"
    assert "quote" not in result[0]
    assert "source_ref" not in result[0]


def test_input_not_mutated():
    item = candidate()
    original = deepcopy(item)

    project(item)

    assert item == original
