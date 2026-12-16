from copy import deepcopy

import pytest

from agent.profile.profile_save_safety import (
    canonical_field,
    is_global_candidate,
    is_potential_profile_fact,
    apply_profile_save_safety,
)


def make_candidate(
    field="financial_profile.monthly_net_income_krw",
    value=3000000,
    status="profile_candidate",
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


# 1. Safe profile candidates

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.household_size", 1),
        ("basic_profile.owns_home", False),
        ("basic_profile.has_regular_income", True),
        ("financial_profile.total_debt_krw", 0),
        ("financial_profile.monthly_net_income_krw", 3000000),
        ("financial_profile.reported_monthly_savings_capacity_krw", 500000),
    ],
)
def test_single_safe_candidate(field, value):
    candidates = [make_candidate(field, value)]

    assert apply_profile_save_safety(candidates) == candidates


# 2. Unresolved competing information

@pytest.mark.parametrize(
    "normalization_status",
    ["extracted", "invalid", "ambiguous", "conflict"],
)
def test_unresolved_competing_information(normalization_status):
    unresolved = make_candidate(
        value=2500000,
        status="needs_clarification",
    )

    unresolved["information"]["status"] = normalization_status

    if normalization_status != "extracted":
        unresolved["information"].pop("value")

    results = apply_profile_save_safety([
        make_candidate(),
        unresolved,
    ])

    assert results[0]["status"] == "needs_clarification"
    assert results[0]["reason"] == "unresolved_competing_information"
    assert results[1] == unresolved


# 3. Unknown subject or context

@pytest.mark.parametrize(
    "overrides",
    [
        {"subject": "unknown"},
        {"context": "unknown"},
        {"assertion": "unknown"},
        {"subject": "unknown", "context": "unknown"},
    ],
)
def test_unknown_competing_information(overrides):
    candidates = [
        make_candidate(),
        make_candidate(
            value=2500000,
            status="needs_clarification",
            **overrides,
        ),
    ]

    results = apply_profile_save_safety(candidates)

    assert results[0]["status"] == "needs_clarification"
    assert results[0]["reason"] == "unresolved_competing_information"


# 4. Corrections and negations

@pytest.mark.parametrize(
    "assertion,status",
    [
        ("correction", "needs_clarification"),
        ("negation", "ignored"),
    ],
)
@pytest.mark.parametrize(
    "value",
    [3000000, 2500000],
)
def test_correction_or_negation_blocks(assertion, status, value):
    candidates = [
        make_candidate(),
        make_candidate(
            value=value,
            status=status,
            assertion=assertion,
        ),
    ]

    results = apply_profile_save_safety(candidates)

    assert results[0]["status"] == "needs_clarification"
    assert results[0]["reason"] == "unresolved_correction_or_negation"


# 5. Unrelated information

@pytest.mark.parametrize(
    "overrides",
    [
        {"subject": "other"},
        {"context": "hypothetical"},
        {"context": "consultation"},
        {"assertion": "question"},
        {"field": "financial_profile.total_assets_krw"},
    ],
)
def test_unrelated_information_does_not_block(overrides):
    candidates = [
        make_candidate(),
        make_candidate(
            value=5000000,
            status="needs_clarification",
            **overrides,
        ),
    ]

    assert apply_profile_save_safety(candidates) == candidates


# 6. Non-global profile candidates

@pytest.mark.parametrize(
    "scope_type",
    ["consultation", "scenario", "task"],
)
def test_non_global_profile_candidate(scope_type):
    candidate = make_candidate(
        scope={
            "scope_type": scope_type,
            "scope_id": "scope-1",
        },
    )

    results = apply_profile_save_safety([candidate])

    assert results[0]["status"] == "needs_clarification"
    assert results[0]["reason"] == "non_global_profile_candidate"


# 7. Global scope representations

def test_explicit_global_scope():
    candidate = make_candidate(
        scope={"scope_type": "global"},
    )

    assert apply_profile_save_safety([candidate]) == [candidate]


def test_implicit_global_scope():
    assert is_global_candidate(make_candidate()) is True


def test_implicit_and_explicit_global_conflict():
    candidates = [
        make_candidate(value=3000000),
        make_candidate(
            value=2500000,
            scope={"scope_type": "global"},
        ),
    ]

    results = apply_profile_save_safety(candidates)

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )

    assert all(
        item["reason"] == "conflicting_profile_values"
        for item in results
    )


def test_implicit_and_explicit_global_same_value():
    candidates = [
        make_candidate(value=3000000),
        make_candidate(
            value=3000000,
            scope={"scope_type": "global"},
        ),
    ]

    assert apply_profile_save_safety(candidates) == candidates


# 8. Scoped competing information

@pytest.mark.parametrize(
    "scope_type",
    ["consultation", "scenario", "task"],
)
def test_non_global_competing_information(scope_type):
    candidates = [
        make_candidate(),
        make_candidate(
            value=5000000,
            status="needs_clarification",
            scope={
                "scope_type": scope_type,
                "scope_id": "scope-1",
            },
        ),
    ]

    assert apply_profile_save_safety(candidates) == candidates


# 9. Conflicting profile values

@pytest.mark.parametrize(
    "field,first,second",
    [
        ("basic_profile.household_size", 1, 2),
        ("basic_profile.owns_home", False, True),
        ("basic_profile.region_sido", "서울특별시", "경기도"),
        ("financial_profile.total_debt_krw", 0, 1000000),
        ("financial_profile.monthly_net_income_krw", 3000000, 2500000),
    ],
)
def test_conflicting_profile_values(field, first, second):
    candidates = [
        make_candidate(field, first),
        make_candidate(field, second),
    ]

    results = apply_profile_save_safety(candidates)

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )

    assert all(
        item["reason"] == "conflicting_profile_values"
        for item in results
    )


# 10. Canonical field aliases

def test_canonical_field_alias():
    candidate = make_candidate(
        field="monthly_net_income_krw",
    )

    assert canonical_field(candidate) == (
        "financial_profile.monthly_net_income_krw"
    )


def test_alias_conflict():
    candidates = [
        make_candidate(),
        make_candidate(
            field="monthly_net_income_krw",
            value=2500000,
        ),
    ]

    results = apply_profile_save_safety(candidates)

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )


# 11. Potential profile facts

@pytest.mark.parametrize(
    "overrides,expected",
    [
        ({}, True),
        ({"subject": "unknown"}, True),
        ({"context": "unknown"}, True),
        ({"assertion": "correction"}, True),
        ({"assertion": "negation"}, True),
        ({"subject": "other"}, False),
        ({"context": "hypothetical"}, False),
        ({"context": "consultation"}, False),
        ({"assertion": "question"}, False),
    ],
)
def test_potential_profile_fact(overrides, expected):
    candidate = make_candidate(**overrides)

    assert is_potential_profile_fact(candidate) is expected


# 12. Non-profile candidates remain unchanged

@pytest.mark.parametrize(
    "status",
    [
        "consultation_only",
        "temporary_only",
        "needs_clarification",
        "ignored",
    ],
)
def test_non_profile_candidate_preserved(status):
    candidate = make_candidate(status=status)

    assert apply_profile_save_safety([candidate]) == [candidate]


# 13. Multiple independent fields

def test_conflict_does_not_block_unrelated_field():
    candidates = [
        make_candidate(value=3000000),
        make_candidate(value=2500000),
        make_candidate(
            field="basic_profile.household_size",
            value=1,
        ),
    ]

    results = apply_profile_save_safety(candidates)

    assert results[0]["status"] == "needs_clarification"
    assert results[1]["status"] == "needs_clarification"
    assert results[2]["status"] == "profile_candidate"


# 14. Order independence

def test_conflict_order_independent():
    candidates = [
        make_candidate(value=3000000),
        make_candidate(value=2500000),
        make_candidate(value=3500000),
    ]

    forward = apply_profile_save_safety(candidates)
    backward = apply_profile_save_safety(
        list(reversed(candidates))
    )

    assert forward == list(reversed(backward))


def test_unresolved_candidate_before_normal_candidate():
    candidates = [
        make_candidate(
            value=2500000,
            status="needs_clarification",
        ),
        make_candidate(),
    ]

    results = apply_profile_save_safety(candidates)

    assert results[1]["status"] == "needs_clarification"


# 15. Input preservation

def test_empty_candidates():
    assert apply_profile_save_safety([]) == []


def test_original_not_modified():
    candidates = [
        make_candidate(value=3000000),
        make_candidate(value=2500000),
    ]

    original = deepcopy(candidates)

    apply_profile_save_safety(candidates)

    assert candidates == original


def test_result_is_independent():
    candidates = [make_candidate()]

    results = apply_profile_save_safety(candidates)

    results[0]["information"]["value"] = 1000000

    assert candidates[0]["information"]["value"] == 3000000


def test_original_order_preserved():
    candidates = [
        make_candidate(value=3000000),
        make_candidate(
            field="basic_profile.household_size",
            value=1,
        ),
        make_candidate(value=2500000),
    ]

    results = apply_profile_save_safety(candidates)

    assert [
        item["information"]["value"]
        for item in results
    ] == [3000000, 1, 2500000]


# Unresolved income persistence safety

UNRESOLVED_INCOME = {
    "type": "income",
    "period": "monthly",
    "raw_amount": "300만원",
    "amount_krw": 3000000,
    "tax_basis": "unknown",
    "quote": "월급은 300만원",
    "method": "rule",
    "turn_id": "turn-001",
    "reason": "unknown_tax_basis",
}


@pytest.mark.parametrize("field,value", [
    ("financial_profile.monthly_net_income_krw", 3000000),
    ("financial_profile.annual_gross_income_krw", 40000000),
])
def test_unresolved_income_blocks_income_fields(field, value):
    results = apply_profile_save_safety(
        [make_candidate(field, value)],
        unresolved_income_candidates=[UNRESOLVED_INCOME],
    )

    assert results[0]["status"] == "needs_clarification"
    assert results[0]["reason"] == "unresolved_income_information"


@pytest.mark.parametrize("field,value", [
    ("basic_profile.region_sido", "서울특별시"),
    ("basic_profile.region_sigungu", "마포구"),
    ("basic_profile.household_size", 1),
    ("basic_profile.employment_status", "employed"),
    ("financial_profile.total_assets_krw", 10000000),
    ("financial_profile.total_debt_krw", 0),
    ("financial_profile.reported_monthly_savings_capacity_krw", 500000),
])
def test_unresolved_income_does_not_block_other_fields(field, value):
    candidates = [make_candidate(field, value)]

    results = apply_profile_save_safety(
        candidates,
        unresolved_income_candidates=[UNRESOLVED_INCOME],
    )

    assert results == candidates


@pytest.mark.parametrize("unresolved", [None, []])
def test_no_unresolved_income(unresolved):
    candidates = [make_candidate()]

    results = apply_profile_save_safety(
        candidates,
        unresolved_income_candidates=unresolved,
    )

    assert results == candidates


def test_unresolved_income_blocks_both_income_fields():
    candidates = [
        make_candidate(),
        make_candidate(
            "financial_profile.annual_gross_income_krw",
            40000000,
        ),
    ]

    results = apply_profile_save_safety(
        candidates,
        unresolved_income_candidates=[UNRESOLVED_INCOME],
    )

    assert all(
        item["status"] == "needs_clarification"
        for item in results
    )

    assert all(
        item["reason"] == "unresolved_income_information"
        for item in results
    )


def test_unresolved_income_preserves_inputs():
    candidates = [make_candidate()]
    unresolved = [deepcopy(UNRESOLVED_INCOME)]

    original_candidates = deepcopy(candidates)
    original_unresolved = deepcopy(unresolved)

    apply_profile_save_safety(
        candidates,
        unresolved_income_candidates=unresolved,
    )

    assert candidates == original_candidates
    assert unresolved == original_unresolved


def test_unresolved_income_without_candidates():
    assert apply_profile_save_safety(
        [],
        unresolved_income_candidates=[UNRESOLVED_INCOME],
    ) == []


@pytest.mark.parametrize("status", [
    "consultation_only",
    "temporary_only",
    "ignored",
    "needs_clarification",
])
def test_unresolved_income_preserves_non_profile_candidates(status):
    candidates = [make_candidate(status=status)]

    results = apply_profile_save_safety(
        candidates,
        unresolved_income_candidates=[UNRESOLVED_INCOME],
    )

    assert results == candidates
