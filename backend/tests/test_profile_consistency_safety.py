from copy import deepcopy
from datetime import date

import pytest

from agent.profile.profile_consistency_safety import (
    apply_profile_consistency_safety,
)
from agent.profile.cross_field_validation import (
    BIRTH_DATE,
    AGE,
    SIDO,
    SIGUNGU,
    TOTAL_ASSETS,
    AVAILABLE_ASSETS,
    TOTAL_DEBT,
    MONTHLY_DEBT_PAYMENT,
)


AS_OF = date(2026, 12, 15)
INCOME = "financial_profile.monthly_net_income_krw"

CODEBOOK = {
    "source": "test_codebook",
    "regions": {
        "11440": {
            "sido": "서울특별시",
            "sigungu": "마포구",
        },
        "41110": {
            "sido": "경기도",
            "sigungu": "수원시",
        },
    },
}


def candidate(field, value, status="profile_candidate",
              reason="actual_self_reported_information"):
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
        "reason": reason,
    }


def existing(field, value):
    result = {
        "field": field,
        "scope": {"scope_type": "global"},
        "status": "available" if value is not None else "missing",
        "source": "profile_db",
    }

    if value is not None:
        result["value"] = value

    return result


def check(candidates, observations=None, codebook=CODEBOOK):
    return apply_profile_consistency_safety(
        candidates,
        observations if observations is not None else [],
        as_of=AS_OF,
        codebook=codebook,
    )


# 1. Valid new information

@pytest.mark.parametrize(
    "field,value",
    [
        (INCOME, 3000000),
        (TOTAL_ASSETS, 10000000),
        (AVAILABLE_ASSETS, 3000000),
        (TOTAL_DEBT, 0),
        (MONTHLY_DEBT_PAYMENT, 300000),
        (BIRTH_DATE, "2000-03-15"),
        (SIDO, "서울특별시"),
        (SIGUNGU, "마포구"),
    ],
)
def test_valid_candidate(field, value):
    result = check([candidate(field, value)])

    assert result[0]["status"] == "profile_candidate"


# 2. Conflicts with existing database values

@pytest.mark.parametrize(
    "old_field,old_value,new_field,new_value,reason",
    [
        (
            TOTAL_ASSETS, 5000000,
            AVAILABLE_ASSETS, 10000000,
            "available_assets_exceed_total_assets",
        ),
        (
            AVAILABLE_ASSETS, 5000000,
            TOTAL_ASSETS, 3000000,
            "available_assets_exceed_total_assets",
        ),
        (
            TOTAL_DEBT, 0,
            MONTHLY_DEBT_PAYMENT, 300000,
            "debt_payment_without_total_debt",
        ),
        (
            MONTHLY_DEBT_PAYMENT, 300000,
            TOTAL_DEBT, 0,
            "debt_payment_without_total_debt",
        ),
        (
            SIDO, "서울특별시",
            SIGUNGU, "수원시",
            "region_mismatch",
        ),
        (
            SIGUNGU, "마포구",
            SIDO, "경기도",
            "region_mismatch",
        ),
    ],
)
def test_conflict_with_existing_profile(
    old_field, old_value, new_field, new_value, reason
):
    result = check(
        [candidate(new_field, new_value)],
        [existing(old_field, old_value)],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == reason


# 3. Consistent updates

@pytest.mark.parametrize(
    "old_field,old_value,new_field,new_value",
    [
        (TOTAL_ASSETS, 10000000, AVAILABLE_ASSETS, 5000000),
        (AVAILABLE_ASSETS, 5000000, TOTAL_ASSETS, 10000000),
        (TOTAL_DEBT, 10000000, MONTHLY_DEBT_PAYMENT, 300000),
        (MONTHLY_DEBT_PAYMENT, 0, TOTAL_DEBT, 0),
        (SIDO, "서울특별시", SIGUNGU, "마포구"),
        (SIGUNGU, "수원시", SIDO, "경기도"),
    ],
)
def test_consistent_update(
    old_field, old_value, new_field, new_value
):
    result = check(
        [candidate(new_field, new_value)],
        [existing(old_field, old_value)],
    )

    assert result[0]["status"] == "profile_candidate"


# 4. Conflicting new candidates

@pytest.mark.parametrize(
    "field1,value1,field2,value2",
    [
        (TOTAL_ASSETS, 5000000, AVAILABLE_ASSETS, 10000000),
        (TOTAL_DEBT, 0, MONTHLY_DEBT_PAYMENT, 300000),
        (SIDO, "서울특별시", SIGUNGU, "수원시"),
    ],
)
def test_conflicting_new_candidates(field1, value1, field2, value2):
    result = check([
        candidate(field1, value1),
        candidate(field2, value2),
    ])

    assert all(
        item["status"] == "needs_clarification"
        for item in result
    )


# 5. Consistent simultaneous updates

@pytest.mark.parametrize(
    "field1,value1,field2,value2",
    [
        (TOTAL_ASSETS, 10000000, AVAILABLE_ASSETS, 8000000),
        (TOTAL_DEBT, 0, MONTHLY_DEBT_PAYMENT, 0),
        (SIDO, "경기도", SIGUNGU, "수원시"),
    ],
)
def test_consistent_new_candidates(field1, value1, field2, value2):
    result = check([
        candidate(field1, value1),
        candidate(field2, value2),
    ])

    assert all(
        item["status"] == "profile_candidate"
        for item in result
    )


def test_moving_to_another_region():
    result = check(
        [
            candidate(SIDO, "경기도"),
            candidate(SIGUNGU, "수원시"),
        ],
        [
            existing(SIDO, "서울특별시"),
            existing(SIGUNGU, "마포구"),
        ],
    )

    assert all(
        item["status"] == "profile_candidate"
        for item in result
    )


# 6. Unrelated candidates remain usable

def test_unrelated_income_candidate_preserved():
    result = check(
        [
            candidate(AVAILABLE_ASSETS, 10000000),
            candidate(INCOME, 3000000),
        ],
        [existing(TOTAL_ASSETS, 5000000)],
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[1]["status"] == "profile_candidate"


# 7. Birth date and self-reported age

@pytest.mark.parametrize("age", [25, 27, 30])
def test_birth_date_age_mismatch(age):
    result = check([
        candidate(BIRTH_DATE, "2000-03-15"),
        candidate(
            AGE, age,
            "consultation_only",
            "self_reported_age",
        ),
    ])

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == "birth_date_age_mismatch"
    assert result[1]["status"] == "consultation_only"


def test_matching_birth_date_and_age():
    result = check([
        candidate(BIRTH_DATE, "2000-03-15"),
        candidate(
            AGE, 26,
            "consultation_only",
            "self_reported_age",
        ),
    ])

    assert result[0]["status"] == "profile_candidate"
    assert result[1]["status"] == "consultation_only"


@pytest.mark.parametrize(
    "birth_date",
    ["2026-12-16", "2030-01-01", "1900-01-01"],
)
def test_invalid_birth_date(birth_date):
    result = check([candidate(BIRTH_DATE, birth_date)])

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == "invalid_birth_date"


# 8. Unverified regions

@pytest.mark.parametrize("codebook", [None, {}, {"regions": {}}])
def test_unverified_region(codebook):
    result = check(
        [candidate(SIGUNGU, "마포구")],
        [existing(SIDO, "서울특별시")],
        codebook=codebook,
    )

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == "region_not_verified"


# 9. Ignore non-authoritative observations

@pytest.mark.parametrize(
    "source",
    ["user_input", "current_consultation", "temporary_scenario"],
)
def test_non_database_observation(source):
    observation = existing(TOTAL_ASSETS, 5000000)
    observation["source"] = source

    result = check(
        [candidate(AVAILABLE_ASSETS, 10000000)],
        [observation],
    )

    assert result[0]["status"] == "profile_candidate"


def test_non_global_observation():
    observation = existing(TOTAL_ASSETS, 5000000)
    observation["scope"] = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    result = check(
        [candidate(AVAILABLE_ASSETS, 10000000)],
        [observation],
    )

    assert result[0]["status"] == "profile_candidate"


# 10. Missing and unavailable database information

@pytest.mark.parametrize(
    "status",
    ["missing", "not_loaded", "failed", "invalid"],
)
def test_unavailable_observation(status):
    observation = existing(TOTAL_ASSETS, None)
    observation["status"] = status

    result = check(
        [candidate(AVAILABLE_ASSETS, 10000000)],
        [observation],
    )

    assert result[0]["status"] == "profile_candidate"


# 11. Existing safety rules remain active

def test_conflicting_same_field_candidates():
    result = check([
        candidate(INCOME, 2500000),
        candidate(INCOME, 3000000),
    ])

    assert all(
        item["status"] == "needs_clarification"
        for item in result
    )


def test_non_global_candidate():
    item = candidate(TOTAL_ASSETS, 5000000)
    item["information"]["scope"] = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    result = check([item])

    assert result[0]["status"] == "needs_clarification"
    assert result[0]["reason"] == "non_global_profile_candidate"


@pytest.mark.parametrize(
    "status",
    [
        "consultation_only",
        "temporary_only",
        "ignored",
        "needs_clarification",
    ],
)
def test_non_profile_candidate_preserved(status):
    item = candidate(INCOME, 3000000, status, "test_reason")

    assert check([item]) == [item]


# 12. Duplicate observations

def test_duplicate_database_observations():
    with pytest.raises(ValueError, match="Duplicate"):
        check(
            [candidate(AVAILABLE_ASSETS, 1000000)],
            [
                existing(TOTAL_ASSETS, 5000000),
                existing(TOTAL_ASSETS, 10000000),
            ],
        )


# 13. Existing inconsistency does not block unrelated updates

def test_existing_inconsistency():
    result = check(
        [candidate(INCOME, 3000000)],
        [
            existing(TOTAL_ASSETS, 5000000),
            existing(AVAILABLE_ASSETS, 10000000),
        ],
    )

    assert result[0]["status"] == "profile_candidate"


# 14. Input preservation

def test_original_inputs_not_modified():
    candidates = [candidate(AVAILABLE_ASSETS, 10000000)]
    observations = [existing(TOTAL_ASSETS, 5000000)]

    original_candidates = deepcopy(candidates)
    original_observations = deepcopy(observations)
    original_codebook = deepcopy(CODEBOOK)

    check(candidates, observations)

    assert candidates == original_candidates
    assert observations == original_observations
    assert CODEBOOK == original_codebook


def test_empty_candidates():
    assert check([]) == []


# Unresolved related information

@pytest.mark.parametrize("unresolved_field,unresolved_value,field,value", [
    (TOTAL_ASSETS, 10000000, AVAILABLE_ASSETS, 5000000),
    (AVAILABLE_ASSETS, 5000000, TOTAL_ASSETS, 10000000),
    (TOTAL_DEBT, 10000000, MONTHLY_DEBT_PAYMENT, 300000),
    (MONTHLY_DEBT_PAYMENT, 300000, TOTAL_DEBT, 10000000),
    (SIDO, "서울특별시", SIGUNGU, "마포구"),
    (SIGUNGU, "마포구", SIDO, "서울특별시"),
])
def test_unresolved_related_information(
    unresolved_field, unresolved_value, field, value
):
    unresolved = candidate(
        unresolved_field,
        unresolved_value,
        status="needs_clarification",
        reason="normalization_unresolved",
    )

    result = check([
        unresolved,
        candidate(field, value),
    ])

    assert result[1]["status"] == "needs_clarification"
    assert result[1]["reason"] == "unresolved_related_information"


@pytest.mark.parametrize("assertion", ["correction", "negation"])
def test_unresolved_related_assertion(assertion):
    unresolved = candidate(
        TOTAL_ASSETS,
        10000000,
        status="needs_clarification",
        reason="unresolved_information",
    )

    unresolved["information"]["assertion"] = assertion

    result = check([
        unresolved,
        candidate(AVAILABLE_ASSETS, 5000000),
    ])

    assert result[1]["status"] == "needs_clarification"
    assert result[1]["reason"] == "unresolved_related_information"


def test_unresolved_related_information_preserves_income():
    result = check([
        candidate(
            TOTAL_ASSETS,
            10000000,
            status="needs_clarification",
            reason="normalization_unresolved",
        ),
        candidate(AVAILABLE_ASSETS, 5000000),
        candidate(INCOME, 3000000),
    ])

    assert result[1]["status"] == "needs_clarification"
    assert result[2]["status"] == "profile_candidate"


@pytest.mark.parametrize("context", ["hypothetical", "consultation"])
def test_non_actual_related_information_does_not_block(context):
    unresolved = candidate(
        TOTAL_ASSETS,
        10000000,
        status="needs_clarification",
        reason="normalization_unresolved",
    )

    unresolved["information"]["context"] = context

    result = check([
        unresolved,
        candidate(AVAILABLE_ASSETS, 5000000),
    ])

    assert result[1]["status"] == "profile_candidate"


def test_other_subject_related_information_does_not_block():
    unresolved = candidate(
        TOTAL_ASSETS,
        10000000,
        status="needs_clarification",
        reason="normalization_unresolved",
    )

    unresolved["information"]["subject"] = "other"

    result = check([
        unresolved,
        candidate(AVAILABLE_ASSETS, 5000000),
    ])

    assert result[1]["status"] == "profile_candidate"
