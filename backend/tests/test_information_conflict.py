from copy import deepcopy

import pytest

from agent.profile.information_conflict import (
    same_value,
    conflict_key,
    detect_information_conflicts,
)


def make_candidate(
    field="basic_profile.age",
    value=26,
    status="consultation_only",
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
        "status": status,
        "reason": "test_candidate",
    }


# 1. Exact value comparison

@pytest.mark.parametrize(
    "left,right,expected",
    [
        (26, 26, True),
        (26, 28, False),
        (0, 0, True),
        (False, False, True),
        (True, True, True),
        (True, 1, False),
        (False, 0, False),
        (26, "26", False),
        ("서울특별시", "서울특별시", True),
        ("서울특별시", "경기도", False),
    ],
)
def test_same_value(left, right, expected):
    assert same_value(left, right) is expected


# 2. Duplicate information

@pytest.mark.parametrize(
    "field,value,status",
    [
        ("basic_profile.age", 26, "consultation_only"),
        ("basic_profile.household_size", 1, "profile_candidate"),
        ("basic_profile.region_sido", "서울특별시", "profile_candidate"),
        ("basic_profile.owns_home", False, "profile_candidate"),
        ("financial_profile.total_debt_krw", 0, "profile_candidate"),
        ("financial_profile.monthly_net_income_krw", 3000000, "profile_candidate"),
    ],
)
def test_duplicate_information(field, value, status):
    candidates = [
        make_candidate(field, value, status),
        make_candidate(field, value, status),
    ]

    results = detect_information_conflicts(candidates)

    assert results[0]["status"] == status
    assert results[1]["status"] == "ignored"
    assert results[1]["reason"] == "duplicate_information"


# 3. Conflicting information

@pytest.mark.parametrize(
    "field,first,second,status",
    [
        ("basic_profile.age", 26, 28, "consultation_only"),
        ("basic_profile.household_size", 1, 2, "profile_candidate"),
        ("basic_profile.region_sido", "서울특별시", "경기도", "profile_candidate"),
        ("basic_profile.owns_home", True, False, "profile_candidate"),
        ("financial_profile.total_debt_krw", 0, 1000000, "profile_candidate"),
        ("financial_profile.monthly_net_income_krw", 3000000, 2500000, "profile_candidate"),
    ],
)
def test_conflicting_information(field, first, second, status):
    candidates = [
        make_candidate(field, first, status),
        make_candidate(field, second, status),
    ]

    results = detect_information_conflicts(candidates)

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )

    assert all(
        item["reason"] == "conflicting_information"
        for item in results
    )


# 4. Multiple candidates

@pytest.mark.parametrize(
    "values",
    [
        [26, 26, 28],
        [26, 28, 26],
        [28, 26, 26],
        [26, 28, 30],
    ],
)
def test_multiple_conflicting_values(values):
    candidates = [
        make_candidate(value=value)
        for value in values
    ]

    results = detect_information_conflicts(candidates)

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )


def test_multiple_identical_values():
    candidates = [
        make_candidate(value=26)
        for _ in range(4)
    ]

    results = detect_information_conflicts(candidates)

    assert [item["status"] for item in results] == [
        "consultation_only",
        "ignored",
        "ignored",
        "ignored",
    ]


# 5. Different fields

def test_different_fields_do_not_conflict():
    candidates = [
        make_candidate(
            field="basic_profile.age",
            value=26,
        ),
        make_candidate(
            field="basic_profile.household_size",
            value=1,
            status="profile_candidate",
        ),
    ]

    assert detect_information_conflicts(candidates) == candidates


# 6. Different subjects

def test_other_subject_does_not_conflict():
    candidates = [
        make_candidate(value=26),
        make_candidate(
            value=28,
            subject="other",
            status="ignored",
        ),
    ]

    assert detect_information_conflicts(candidates) == candidates


# 7. Different contexts

@pytest.mark.parametrize(
    "first_context,second_context",
    [
        ("actual", "hypothetical"),
        ("actual", "consultation"),
        ("consultation", "hypothetical"),
    ],
)
def test_different_contexts_do_not_conflict(
    first_context,
    second_context,
):
    candidates = [
        make_candidate(
            value=26,
            context=first_context,
        ),
        make_candidate(
            value=28,
            context=second_context,
        ),
    ]

    assert detect_information_conflicts(candidates) == candidates


# 8. Different scopes

@pytest.mark.parametrize(
    "scope_type",
    ["consultation", "scenario", "task"],
)
def test_different_scope_ids_do_not_conflict(scope_type):
    candidates = [
        make_candidate(
            value=26,
            scope={
                "scope_type": scope_type,
                "scope_id": "scope-1",
            },
        ),
        make_candidate(
            value=28,
            scope={
                "scope_type": scope_type,
                "scope_id": "scope-2",
            },
        ),
    ]

    assert detect_information_conflicts(candidates) == candidates


@pytest.mark.parametrize(
    "scope_type",
    ["consultation", "scenario", "task"],
)
def test_same_scope_conflicts(scope_type):
    scope = {
        "scope_type": scope_type,
        "scope_id": "scope-1",
    }

    candidates = [
        make_candidate(value=26, scope=scope),
        make_candidate(value=28, scope=scope),
    ]

    results = detect_information_conflicts(candidates)

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )


def test_different_scope_types_do_not_conflict():
    candidates = [
        make_candidate(
            value=26,
            scope={"scope_type": "global"},
        ),
        make_candidate(
            value=28,
            scope={
                "scope_type": "scenario",
                "scope_id": "scenario-1",
            },
        ),
    ]

    assert detect_information_conflicts(candidates) == candidates


# 9. Unusable candidates

@pytest.mark.parametrize(
    "status",
    ["ignored", "needs_clarification"],
)
def test_unusable_candidate_preserved(status):
    candidates = [
        make_candidate(value=26),
        make_candidate(value=28, status=status),
    ]

    assert detect_information_conflicts(candidates) == candidates


@pytest.mark.parametrize(
    "normalization_status",
    ["invalid", "ambiguous", "conflict"],
)
def test_unresolved_normalization_skipped(normalization_status):
    unresolved = make_candidate()
    unresolved["information"]["status"] = normalization_status
    unresolved["information"].pop("value")

    candidates = [
        make_candidate(value=26),
        unresolved,
    ]

    assert detect_information_conflicts(candidates) == candidates


# 10. Canonical field aliases

def test_alias_fields_conflict():
    candidates = [
        make_candidate(field="age", value=26),
        make_candidate(field="basic_profile.age", value=28),
    ]

    results = detect_information_conflicts(candidates)

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )


def test_alias_fields_duplicate():
    candidates = [
        make_candidate(field="age", value=26),
        make_candidate(field="basic_profile.age", value=26),
    ]

    results = detect_information_conflicts(candidates)

    assert results[1]["reason"] == "duplicate_information"


# 11. Extraction method independence

def test_rule_and_llm_duplicate():
    candidates = [
        make_candidate(value=26, method="rule"),
        make_candidate(value=26, method="llm"),
    ]

    results = detect_information_conflicts(candidates)

    assert results[1]["reason"] == "duplicate_information"


def test_rule_and_llm_conflict():
    candidates = [
        make_candidate(value=26, method="rule"),
        make_candidate(value=28, method="llm"),
    ]

    results = detect_information_conflicts(candidates)

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )


# 12. Conflict key

def test_conflict_key_canonical_field():
    first = make_candidate(field="age")
    second = make_candidate(field="basic_profile.age")

    assert conflict_key(first) == conflict_key(second)


def test_conflict_key_independent_of_value():
    first = make_candidate(value=26)
    second = make_candidate(value=28)

    assert conflict_key(first) == conflict_key(second)


# 13. Independent groups

def test_conflict_does_not_affect_other_fields():
    candidates = [
        make_candidate(value=26),
        make_candidate(value=28),
        make_candidate(
            field="basic_profile.household_size",
            value=1,
            status="profile_candidate",
        ),
    ]

    results = detect_information_conflicts(candidates)

    assert results[0]["status"] == "needs_clarification"
    assert results[1]["status"] == "needs_clarification"
    assert results[2]["status"] == "profile_candidate"


# 14. Input preservation

def test_empty_candidates():
    assert detect_information_conflicts([]) == []


def test_single_candidate():
    candidates = [make_candidate()]

    assert detect_information_conflicts(candidates) == candidates


def test_original_not_modified():
    candidates = [
        make_candidate(value=26),
        make_candidate(value=28),
    ]

    original = deepcopy(candidates)

    detect_information_conflicts(candidates)

    assert candidates == original


def test_result_is_independent():
    candidates = [make_candidate()]

    results = detect_information_conflicts(candidates)
    results[0]["information"]["value"] = 30

    assert candidates[0]["information"]["value"] == 26


def test_original_order_preserved():
    candidates = [
        make_candidate(value=26),
        make_candidate(
            field="basic_profile.household_size",
            value=1,
        ),
        make_candidate(value=28),
    ]

    results = detect_information_conflicts(candidates)

    assert [
        item["information"]["value"]
        for item in results
    ] == [26, 1, 28]
