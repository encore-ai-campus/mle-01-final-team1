from copy import deepcopy

import pytest

from agent.profile.profile_change_detection import (
    detect_profile_change,
)


def make_candidate(
    field="financial_profile.monthly_net_income_krw",
    value=3000000,
    candidate_status="profile_candidate",
    **overrides,
):
    information = {
        "field": field,
        "value": value,
        "status": "extracted",
        "quote": "test quote",
        "method": "rule",
        "subject": "self",
        "context": "actual",
        "assertion": "statement",
        "turn_id": "turn-001",
    }

    information.update(overrides)

    return {
        "information": information,
        "status": candidate_status,
        "reason": "test_candidate",
    }


def make_existing(
    field="financial_profile.monthly_net_income_krw",
    value=2500000,
    status="available",
    source="profile_db",
    **overrides,
):
    result = {
        "field": field,
        "scope": {"scope_type": "global"},
        "status": status,
        "source": source,
    }

    if status == "available":
        result["value"] = value

    result.update(overrides)

    return result


# 1. Create new profile values

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.birth_date", "2000-03-15"),
        ("basic_profile.region_sido", "서울특별시"),
        ("basic_profile.region_sigungu", "마포구"),
        ("basic_profile.household_size", 1),
        ("basic_profile.employment_status", "employed"),
        ("basic_profile.has_regular_income", True),
        ("basic_profile.owns_home", False),
        ("basic_profile.marital_status", "single"),
        ("financial_profile.monthly_net_income_krw", 3000000),
        ("financial_profile.annual_gross_income_krw", 40000000),
        ("financial_profile.monthly_living_expenses_krw", 1000000),
        ("financial_profile.reported_monthly_savings_capacity_krw", 500000),
        ("financial_profile.total_assets_krw", 10000000),
        ("financial_profile.available_assets_krw", 3000000),
        ("financial_profile.total_debt_krw", 0),
        ("financial_profile.monthly_debt_payment_krw", 0),
    ],
)
def test_create_profile_value(field, value):
    result = detect_profile_change(
        make_candidate(field, value),
        make_existing(field, status="missing"),
    )

    assert result["action"] == "create"
    assert result["reason"] == "new_profile_value"
    assert result["value"] == value
    assert result["previous_value"] is None


# 2. Unchanged profile values

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.household_size", 1),
        ("basic_profile.region_sido", "서울특별시"),
        ("basic_profile.owns_home", False),
        ("basic_profile.has_regular_income", True),
        ("financial_profile.total_debt_krw", 0),
        ("financial_profile.monthly_net_income_krw", 3000000),
    ],
)
def test_unchanged_profile_value(field, value):
    result = detect_profile_change(
        make_candidate(field, value),
        make_existing(field, value),
    )

    assert result["action"] == "unchanged"
    assert result["reason"] == "same_profile_value"
    assert result["value"] == value
    assert result["previous_value"] == value


# 3. Changed profile values

@pytest.mark.parametrize(
    "field,previous,current",
    [
        ("basic_profile.household_size", 1, 2),
        ("basic_profile.region_sido", "서울특별시", "경기도"),
        ("basic_profile.owns_home", False, True),
        ("basic_profile.has_regular_income", True, False),
        ("financial_profile.total_debt_krw", 1000000, 0),
        ("financial_profile.total_debt_krw", 0, 1000000),
        ("financial_profile.monthly_net_income_krw", 3000000, 2500000),
        (
            "financial_profile.reported_monthly_savings_capacity_krw",
            500000,
            400000,
        ),
    ],
)
def test_update_profile_value(field, previous, current):
    result = detect_profile_change(
        make_candidate(field, current),
        make_existing(field, previous),
    )

    assert result["action"] == "update"
    assert result["reason"] == "changed_profile_value"
    assert result["previous_value"] == previous
    assert result["value"] == current


# 4. Non-persistent candidates

@pytest.mark.parametrize(
    "candidate_status",
    [
        "consultation_only",
        "temporary_only",
        "needs_clarification",
        "ignored",
    ],
)
def test_non_profile_candidate(candidate_status):
    result = detect_profile_change(
        make_candidate(candidate_status=candidate_status),
        make_existing(),
    )

    assert result["action"] == "not_applicable"
    assert result["reason"] == "not_profile_candidate"


# 5. Unsupported profile fields

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.age", 26),
        ("basic_profile.risk_tolerance", "moderate"),
        ("basic_profile.goals", []),
        ("financial_profile.holdings", []),
        ("financial_profile.liabilities", []),
        ("financial_profile.policy_benefits", []),
    ],
)
def test_unsupported_profile_field(field, value):
    result = detect_profile_change(
        make_candidate(field, value),
        None,
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "unsupported_profile_field"


# 6. Invalid candidate context

@pytest.mark.parametrize(
    "overrides",
    [
        {"subject": "other"},
        {"subject": "unknown"},
        {"context": "hypothetical"},
        {"context": "consultation"},
        {"context": "unknown"},
        {"assertion": "question"},
        {"assertion": "negation"},
        {"assertion": "correction"},
        {"assertion": "unknown"},
        {"status": "invalid"},
        {"status": "ambiguous"},
        {"status": "conflict"},
    ],
)
def test_invalid_candidate_context(overrides):
    result = detect_profile_change(
        make_candidate(**overrides),
        make_existing(),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "invalid_candidate_context"


# 7. Candidate scope

@pytest.mark.parametrize(
    "scope_type",
    ["consultation", "scenario", "task"],
)
def test_non_global_candidate(scope_type):
    result = detect_profile_change(
        make_candidate(
            scope={
                "scope_type": scope_type,
                "scope_id": "scope-1",
            }
        ),
        make_existing(),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "non_global_candidate"


def test_explicit_global_candidate():
    result = detect_profile_change(
        make_candidate(scope={"scope_type": "global"}),
        make_existing(),
    )

    assert result["action"] == "update"


# 8. Invalid candidate values

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.household_size", 0),
        ("basic_profile.household_size", True),
        ("basic_profile.owns_home", 1),
        ("basic_profile.has_regular_income", "yes"),
        ("basic_profile.birth_date", "invalid-date"),
        ("basic_profile.employment_status", "invalid-status"),
        ("financial_profile.monthly_net_income_krw", -1),
        ("financial_profile.monthly_net_income_krw", True),
        ("financial_profile.monthly_net_income_krw", "3000000"),
        ("financial_profile.monthly_net_income_krw", None),
    ],
)
def test_invalid_candidate_value(field, value):
    result = detect_profile_change(
        make_candidate(field, value),
        make_existing(field, status="missing"),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "invalid_candidate_value"


def test_missing_candidate_value():
    candidate = make_candidate()
    candidate["information"].pop("value")

    result = detect_profile_change(
        candidate,
        make_existing(),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "candidate_value_missing"


# 9. Missing DB observation

def test_profile_not_loaded():
    result = detect_profile_change(
        make_candidate(),
        None,
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "profile_not_loaded"


# 10. Unavailable DB values

@pytest.mark.parametrize(
    "status",
    [
        "not_loaded",
        "failed",
        "declined",
        "ambiguous",
        "invalid",
        "not_applicable",
    ],
)
def test_profile_value_unavailable(status):
    result = detect_profile_change(
        make_candidate(),
        make_existing(status=status),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "profile_value_unavailable"


# 11. Invalid DB observations

@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "unknown"},
        {"value": -1},
        {"value": True},
        {"value": None},
        {"scope": {"scope_type": "unknown"}},
        {"unexpected_key": "invalid"},
    ],
)
def test_invalid_profile_observation(overrides):
    result = detect_profile_change(
        make_candidate(),
        make_existing(**overrides),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "invalid_profile_observation"


def test_available_observation_without_value():
    existing = make_existing()
    existing.pop("value")

    result = detect_profile_change(
        make_candidate(),
        existing,
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "invalid_profile_observation"


# 12. Field mismatch

def test_profile_field_mismatch():
    result = detect_profile_change(
        make_candidate(),
        make_existing(
            field="financial_profile.total_assets_krw",
        ),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "profile_field_mismatch"


# 13. Observation scope

@pytest.mark.parametrize(
    "scope_type",
    ["consultation", "scenario", "task"],
)
def test_non_global_observation(scope_type):
    result = detect_profile_change(
        make_candidate(),
        make_existing(
            scope={
                "scope_type": scope_type,
                "scope_id": "scope-1",
            }
        ),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "non_global_observation"


# 14. Untrusted observation source

@pytest.mark.parametrize(
    "source",
    [
        "user_input",
        "current_consultation",
        "temporary_scenario",
    ],
)
@pytest.mark.parametrize(
    "status",
    ["available", "missing"],
)
def test_untrusted_profile_source(source, status):
    result = detect_profile_change(
        make_candidate(),
        make_existing(
            source=source,
            status=status,
        ),
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "untrusted_profile_source"


def test_missing_observation_without_source():
    existing = make_existing(status="missing")
    existing.pop("source")

    result = detect_profile_change(
        make_candidate(),
        existing,
    )

    assert result["action"] == "blocked"
    assert result["reason"] == "untrusted_profile_source"


# 15. Canonical field aliases

def test_candidate_field_alias():
    result = detect_profile_change(
        make_candidate(
            field="monthly_net_income_krw",
        ),
        make_existing(),
    )

    assert result["action"] == "update"
    assert result["field"] == "financial_profile.monthly_net_income_krw"


# 16. Input preservation

def test_candidate_not_modified():
    candidate = make_candidate()
    original = deepcopy(candidate)

    detect_profile_change(candidate, make_existing())

    assert candidate == original


def test_existing_not_modified():
    existing = make_existing()
    original = deepcopy(existing)

    detect_profile_change(make_candidate(), existing)

    assert existing == original


# 17. Decision is not a save receipt

def test_change_decision_does_not_claim_saved():
    result = detect_profile_change(
        make_candidate(),
        make_existing(),
    )

    assert result["action"] == "update"
    assert "status" not in result


def test_blocked_decision_has_no_values():
    result = detect_profile_change(
        make_candidate(),
        None,
    )

    assert result["action"] == "blocked"
    assert "value" not in result
    assert "previous_value" not in result
