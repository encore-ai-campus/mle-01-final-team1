from copy import deepcopy

import pytest

from agent.profile.profile_read_planner import plan_profile_reads
from agent.profile.contract_validation import (
    validate_information_request,
)


SIDO = "basic_profile.region_sido"
SIGUNGU = "basic_profile.region_sigungu"
BIRTH_DATE = "basic_profile.birth_date"
AGE = "basic_profile.age"

TOTAL_ASSETS = "financial_profile.total_assets_krw"
AVAILABLE_ASSETS = "financial_profile.available_assets_krw"
TOTAL_DEBT = "financial_profile.total_debt_krw"
MONTHLY_DEBT_PAYMENT = "financial_profile.monthly_debt_payment_krw"
INCOME = "financial_profile.monthly_net_income_krw"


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


def fields(candidates):
    return {
        request["field"]
        for request in plan_profile_reads(candidates)
    }


# 1. Individual profile fields

@pytest.mark.parametrize(
    "field,value",
    [
        (BIRTH_DATE, "2000-03-15"),
        (INCOME, 3000000),
        ("basic_profile.household_size", 1),
        ("basic_profile.owns_home", False),
        ("basic_profile.employment_status", "employee"),
        ("basic_profile.has_regular_income", True),
        ("basic_profile.marital_status", "single"),
        ("financial_profile.annual_gross_income_krw", 40000000),
        ("financial_profile.monthly_living_expenses_krw", 1000000),
        ("financial_profile.reported_monthly_savings_capacity_krw", 500000),
    ],
)
def test_individual_field(field, value):
    assert fields([candidate(field, value)]) == {field}


# 2. Related field dependencies

@pytest.mark.parametrize(
    "field,value,expected",
    [
        (SIDO, "서울특별시", {SIDO, SIGUNGU}),
        (SIGUNGU, "마포구", {SIDO, SIGUNGU}),
        (TOTAL_ASSETS, 10000000, {TOTAL_ASSETS, AVAILABLE_ASSETS}),
        (AVAILABLE_ASSETS, 5000000, {TOTAL_ASSETS, AVAILABLE_ASSETS}),
        (TOTAL_DEBT, 10000000, {TOTAL_DEBT, MONTHLY_DEBT_PAYMENT}),
        (MONTHLY_DEBT_PAYMENT, 300000, {TOTAL_DEBT, MONTHLY_DEBT_PAYMENT}),
    ],
)
def test_related_fields(field, value, expected):
    assert fields([candidate(field, value)]) == expected


# 3. Duplicate read prevention

@pytest.mark.parametrize(
    "items,expected",
    [
        (
            [candidate(SIDO, "서울특별시"),
             candidate(SIGUNGU, "마포구")],
            {SIDO, SIGUNGU},
        ),
        (
            [candidate(TOTAL_ASSETS, 10000000),
             candidate(AVAILABLE_ASSETS, 5000000)],
            {TOTAL_ASSETS, AVAILABLE_ASSETS},
        ),
        (
            [candidate(TOTAL_DEBT, 10000000),
             candidate(MONTHLY_DEBT_PAYMENT, 300000)],
            {TOTAL_DEBT, MONTHLY_DEBT_PAYMENT},
        ),
        (
            [candidate(INCOME, 3000000),
             candidate(INCOME, 3000000)],
            {INCOME},
        ),
    ],
)
def test_duplicate_reads(items, expected):
    requests = plan_profile_reads(items)

    assert len(requests) == len(expected)
    assert {item["field"] for item in requests} == expected


# 4. Exclude non-profile candidates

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
    assert plan_profile_reads([
        candidate(INCOME, 3000000, status)
    ]) == []


def test_self_reported_age():
    assert plan_profile_reads([
        candidate(AGE, 26, "consultation_only")
    ]) == []


# 5. Existing save safety rules

def test_conflicting_candidates():
    assert plan_profile_reads([
        candidate(INCOME, 2500000),
        candidate(INCOME, 3000000),
    ]) == []


@pytest.mark.parametrize("assertion", ["correction", "negation"])
def test_unresolved_assertion(assertion):
    other = candidate(INCOME, 2500000, "needs_clarification")
    other["information"]["assertion"] = assertion

    assert plan_profile_reads([
        candidate(INCOME, 3000000),
        other,
    ]) == []


def test_non_global_candidate():
    item = candidate(INCOME, 3000000)
    item["information"]["scope"] = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    assert plan_profile_reads([item]) == []


def test_unrelated_candidate_preserved():
    assert fields([
        candidate(INCOME, 2500000),
        candidate(INCOME, 3000000),
        candidate(TOTAL_ASSETS, 10000000),
    ]) == {TOTAL_ASSETS, AVAILABLE_ASSETS}


# 6. Canonical field aliases

@pytest.mark.parametrize(
    "alias,value,expected",
    [
        ("region_sido", "서울특별시", {SIDO, SIGUNGU}),
        ("region_sigungu", "마포구", {SIDO, SIGUNGU}),
        ("monthly_net_income_krw", 3000000, {INCOME}),
        ("total_assets_krw", 10000000, {TOTAL_ASSETS, AVAILABLE_ASSETS}),
    ],
)
def test_field_alias(alias, value, expected):
    assert fields([candidate(alias, value)]) == expected


# 7. Multiple dependency groups

def test_multiple_groups():
    assert fields([
        candidate(SIDO, "서울특별시"),
        candidate(AVAILABLE_ASSETS, 5000000),
        candidate(TOTAL_DEBT, 10000000),
        candidate(INCOME, 3000000),
    ]) == {
        SIDO,
        SIGUNGU,
        TOTAL_ASSETS,
        AVAILABLE_ASSETS,
        TOTAL_DEBT,
        MONTHLY_DEBT_PAYMENT,
        INCOME,
    }


# 8. Request contract validation

def test_request_contract():
    requests = plan_profile_reads([
        candidate(SIDO, "서울특별시"),
        candidate(INCOME, 3000000),
    ])

    for request in requests:
        validate_information_request(request)

        assert request["requirement"] == "required"
        assert request["scope"] == {"scope_type": "global"}
        assert request["purpose"] == "profile_save_validation"


def test_deterministic_order():
    items = [
        candidate(INCOME, 3000000),
        candidate(SIDO, "서울특별시"),
        candidate(TOTAL_ASSETS, 10000000),
    ]

    assert plan_profile_reads(items) == plan_profile_reads(
        list(reversed(items))
    )


# 9. Invalid profile candidate category

def test_invalid_derived_candidate():
    with pytest.raises(ValueError, match="Invalid profile candidate"):
        plan_profile_reads([candidate(AGE, 26)])


# 10. Input preservation

def test_original_candidates_not_modified():
    items = [
        candidate(INCOME, 2500000),
        candidate(INCOME, 3000000),
        candidate(TOTAL_ASSETS, 10000000),
    ]

    original = deepcopy(items)

    plan_profile_reads(items)

    assert items == original


def test_empty_candidates():
    assert plan_profile_reads([]) == []
