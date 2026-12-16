from copy import deepcopy

import pytest

from agent.profile.profile_read_safety import (
    apply_profile_read_safety,
)


INCOME = "financial_profile.monthly_net_income_krw"
SIDO = "basic_profile.region_sido"
SIGUNGU = "basic_profile.region_sigungu"
TOTAL_ASSETS = "financial_profile.total_assets_krw"
AVAILABLE_ASSETS = "financial_profile.available_assets_krw"
TOTAL_DEBT = "financial_profile.total_debt_krw"
MONTHLY_DEBT_PAYMENT = "financial_profile.monthly_debt_payment_krw"


def candidate(field, value, status="profile_candidate"):
    return {
        "information": {
            "field": field,
            "value": value,
            "status": "extracted",
            "quote": str(value),
            "method": "rule",
            "subject": "self",
            "context": "actual",
            "assertion": "statement",
            "turn_id": "turn-1",
            "scope": {"scope_type": "global"},
        },
        "status": status,
        "reason": "test_candidate",
    }


def observation(field, status="available",
                value=3000000, source="profile_db"):
    result = {
        "field": field,
        "scope": {"scope_type": "global"},
        "status": status,
    }

    if source is not None:
        result["source"] = source

    if status == "available":
        result["value"] = value

    return result


def check(candidates, observations):
    return apply_profile_read_safety(
        candidates, observations
    )


# 1. Successful database reads

@pytest.mark.parametrize("status", ["available", "missing"])
def test_successful_read(status):
    result = check(
        [candidate(INCOME, 3000000)],
        [observation(INCOME, status)],
    )

    assert result[0]["status"] == "profile_candidate"


# 2. Unavailable database reads

@pytest.mark.parametrize(
    "status",
    [
        "not_loaded",
        "failed",
        "invalid",
        "ambiguous",
        "declined",
        "not_applicable",
    ],
)
def test_unavailable_read(status):
    result = check(
        [candidate(INCOME, 3000000)],
        [observation(INCOME, status)],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == (
        "required_profile_read_unavailable"
    )


# 3. Missing observation

def test_missing_observation():
    result = check(
        [candidate(INCOME, 3000000)],
        [],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == (
        "required_profile_read_missing"
    )


# 4. Untrusted observation sources

@pytest.mark.parametrize(
    "source",
    [
        "user_input",
        "current_consultation",
        "temporary_scenario",
    ],
)
def test_untrusted_source(source):
    result = check(
        [candidate(INCOME, 3000000)],
        [observation(INCOME, source=source)],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == (
        "untrusted_profile_read_source"
    )


def test_missing_source():
    result = check(
        [candidate(INCOME, 3000000)],
        [observation(INCOME, "missing", source=None)],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == (
        "untrusted_profile_read_source"
    )


# 5. Successful dependency reads

@pytest.mark.parametrize(
    "field,value,related_field,related_value",
    [
        (SIDO, "서울특별시", SIGUNGU, "마포구"),
        (SIGUNGU, "마포구", SIDO, "서울특별시"),
        (TOTAL_ASSETS, 10000000, AVAILABLE_ASSETS, 5000000),
        (AVAILABLE_ASSETS, 5000000, TOTAL_ASSETS, 10000000),
        (TOTAL_DEBT, 10000000, MONTHLY_DEBT_PAYMENT, 300000),
        (MONTHLY_DEBT_PAYMENT, 300000, TOTAL_DEBT, 10000000),
    ],
)
def test_dependency_reads(
    field, value, related_field, related_value
):
    result = check(
        [candidate(field, value)],
        [
            observation(field, value=value),
            observation(related_field, value=related_value),
        ],
    )

    assert result[0]["status"] == "profile_candidate"


# 6. Failed dependency reads

@pytest.mark.parametrize(
    "status",
    ["failed", "not_loaded", "invalid", "ambiguous"],
)
def test_failed_dependency(status):
    result = check(
        [candidate(AVAILABLE_ASSETS, 5000000)],
        [
            observation(AVAILABLE_ASSETS),
            observation(TOTAL_ASSETS, status),
        ],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == (
        "required_profile_read_unavailable"
    )


def test_missing_dependency():
    result = check(
        [candidate(AVAILABLE_ASSETS, 5000000)],
        [observation(AVAILABLE_ASSETS)],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == (
        "required_profile_read_missing"
    )


def test_dependency_confirmed_missing():
    result = check(
        [candidate(AVAILABLE_ASSETS, 5000000)],
        [
            observation(AVAILABLE_ASSETS),
            observation(TOTAL_ASSETS, "missing"),
        ],
    )

    assert result[0]["status"] == "profile_candidate"


# 7. Independent candidates remain usable

def test_independent_candidate():
    result = check(
        [
            candidate(AVAILABLE_ASSETS, 5000000),
            candidate(INCOME, 3000000),
        ],
        [
            observation(AVAILABLE_ASSETS),
            observation(TOTAL_ASSETS, "failed"),
            observation(INCOME),
        ],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[1]["status"] == "profile_candidate"


# 8. Non-global observations

@pytest.mark.parametrize(
    "scope_type",
    ["consultation", "scenario", "task"],
)
def test_non_global_observation(scope_type):
    item = observation(INCOME)

    item["scope"] = {
        "scope_type": scope_type,
        "scope_id": "scope-1",
    }

    result = check(
        [candidate(INCOME, 3000000)],
        [item],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == (
        "required_profile_read_missing"
    )


# 9. Non-profile candidates remain unchanged

@pytest.mark.parametrize(
    "status",
    [
        "consultation_only",
        "temporary_only",
        "needs_clarification",
        "ignored",
    ],
)
def test_non_profile_candidate(status):
    item = candidate(INCOME, 3000000, status)

    assert check([item], []) == [item]


# 10. Existing safety rules

def test_conflicting_candidates():
    result = check(
        [
            candidate(INCOME, 2500000),
            candidate(INCOME, 3000000),
        ],
        [observation(INCOME)],
    )

    assert all(
        item["status"] == "needs_clarification"
        and item["reason"] == "conflicting_profile_values"
        for item in result
    )


def test_non_global_candidate():
    item = candidate(INCOME, 3000000)

    item["information"]["scope"] = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    result = check([item], [observation(INCOME)])

    assert result[0]["reason"] == (
        "non_global_profile_candidate"
    )


# 11. Canonical field aliases

@pytest.mark.parametrize(
    "candidate_field,observation_field",
    [
        ("monthly_net_income_krw", INCOME),
        (INCOME, "monthly_net_income_krw"),
    ],
)
def test_field_alias(candidate_field, observation_field):
    result = check(
        [candidate(candidate_field, 3000000)],
        [observation(observation_field)],
    )

    assert result[0]["status"] == "profile_candidate"


# 12. Duplicate observations

def test_duplicate_observations():
    with pytest.raises(ValueError, match="Duplicate"):
        check(
            [candidate(INCOME, 3000000)],
            [
                observation(INCOME),
                observation(INCOME),
            ],
        )


def test_duplicate_alias_observations():
    with pytest.raises(ValueError, match="Duplicate"):
        check(
            [candidate(INCOME, 3000000)],
            [
                observation(INCOME),
                observation("monthly_net_income_krw"),
            ],
        )


# 13. Invalid observation contract

def test_invalid_observation():
    item = observation(INCOME)
    del item["value"]

    with pytest.raises(ValueError):
        check(
            [candidate(INCOME, 3000000)],
            [item],
        )


# 14. Input preservation

def test_original_inputs_not_modified():
    candidates = [candidate(INCOME, 3000000)]
    observations = [observation(INCOME, "failed")]

    original_candidates = deepcopy(candidates)
    original_observations = deepcopy(observations)

    check(candidates, observations)

    assert candidates == original_candidates
    assert observations == original_observations


def test_empty_inputs():
    assert check([], []) == []
