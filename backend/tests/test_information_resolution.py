from copy import deepcopy

import pytest

from agent.profile.information_resolution import (
    PROFILE_CANDIDATE_FIELDS,
    resolve_processed_information,
    resolve_processed_candidates,
)


def make_processed(
    field="basic_profile.age",
    value=26,
    evidence_status="verified",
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
        "evidence": {
            "status": evidence_status,
            "reason": "test_evidence",
        },
    }


# 1. Permanent profile candidates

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
        ("financial_profile.monthly_net_income_krw", 2500000),
        ("financial_profile.annual_gross_income_krw", 36000000),
        ("financial_profile.monthly_living_expenses_krw", 1000000),
        ("financial_profile.reported_monthly_savings_capacity_krw", 500000),
        ("financial_profile.total_assets_krw", 10000000),
        ("financial_profile.available_assets_krw", 3000000),
        ("financial_profile.total_debt_krw", 0),
        ("financial_profile.monthly_debt_payment_krw", 0),
    ],
)
def test_profile_candidate(field, value):
    result = resolve_processed_information(
        make_processed(field=field, value=value)
    )

    assert result["status"] == "profile_candidate"
    assert result["reason"] == "actual_self_reported_information"
    assert result["information"]["value"] == value


# 2. Age is consultation-only

@pytest.mark.parametrize("age", [0, 26, 65, 120])
def test_age_consultation_only(age):
    result = resolve_processed_information(
        make_processed(value=age)
    )

    assert result["status"] == "consultation_only"
    assert result["reason"] == "self_reported_age"


# 3. Temporary information

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.age", 30),
        ("basic_profile.household_size", 2),
        ("basic_profile.owns_home", True),
        ("financial_profile.monthly_net_income_krw", 5000000),
        ("financial_profile.total_assets_krw", 20000000),
    ],
)
def test_hypothetical_information(field, value):
    result = resolve_processed_information(
        make_processed(
            field=field,
            value=value,
            context="hypothetical",
        )
    )

    assert result["status"] == "temporary_only"
    assert result["reason"] == "hypothetical_information"


# 4. Current consultation information

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.age", 26),
        ("basic_profile.region_sido", "서울특별시"),
        ("financial_profile.reported_monthly_savings_capacity_krw", 500000),
        ("financial_profile.available_assets_krw", 3000000),
    ],
)
def test_consultation_information(field, value):
    result = resolve_processed_information(
        make_processed(
            field=field,
            value=value,
            context="consultation",
        )
    )

    assert result["status"] == "consultation_only"
    assert result["reason"] == "consultation_information"


# 5. Other subjects

@pytest.mark.parametrize(
    "context",
    ["actual", "consultation", "hypothetical", "unknown"],
)
def test_other_subject_ignored(context):
    result = resolve_processed_information(
        make_processed(
            subject="other",
            context=context,
        )
    )

    assert result["status"] == "ignored"
    assert result["reason"] == "other_subject"


# 6. Questions and negations

@pytest.mark.parametrize(
    "assertion",
    ["question", "negation"],
)
@pytest.mark.parametrize(
    "context",
    ["actual", "consultation", "hypothetical"],
)
def test_not_asserted_fact(assertion, context):
    result = resolve_processed_information(
        make_processed(
            assertion=assertion,
            context=context,
        )
    )

    assert result["status"] == "ignored"
    assert result["reason"] == "not_asserted_fact"


# 7. Unsuccessful normalization

@pytest.mark.parametrize(
    "status",
    ["invalid", "ambiguous", "conflict"],
)
def test_normalization_unresolved(status):
    processed = make_processed(
        status=status,
        evidence_status="skipped",
        reason="unresolved_value",
    )

    processed["information"].pop("value")

    result = resolve_processed_information(processed)

    assert result["status"] == "needs_clarification"
    assert result["reason"] == "normalization_unresolved"


# 8. Evidence failure

@pytest.mark.parametrize(
    "evidence_status",
    ["mismatch", "ambiguous", "unverified", "skipped"],
)
@pytest.mark.parametrize(
    "context",
    ["actual", "consultation", "hypothetical"],
)
def test_evidence_not_verified(evidence_status, context):
    result = resolve_processed_information(
        make_processed(
            evidence_status=evidence_status,
            context=context,
        )
    )

    assert result["status"] == "needs_clarification"
    assert result["reason"] == "evidence_not_verified"


# 9. Unknown classification

@pytest.mark.parametrize(
    "overrides",
    [
        {"subject": "unknown"},
        {"context": "unknown"},
        {"assertion": "unknown"},
        {
            "subject": "unknown",
            "context": "unknown",
            "assertion": "unknown",
        },
    ],
)
def test_context_unresolved(overrides):
    result = resolve_processed_information(
        make_processed(**overrides)
    )

    assert result["status"] == "needs_clarification"
    assert result["reason"] == "context_unresolved"


# 10. Corrections

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.age", 27),
        ("basic_profile.region_sido", "서울특별시"),
        ("financial_profile.monthly_net_income_krw", 3000000),
        ("financial_profile.reported_monthly_savings_capacity_krw", 400000),
    ],
)
def test_correction_requires_resolution(field, value):
    result = resolve_processed_information(
        make_processed(
            field=field,
            value=value,
            assertion="correction",
        )
    )

    assert result["status"] == "needs_clarification"
    assert result["reason"] == "correction_requires_resolution"


# 11. Unsupported persistent fields

@pytest.mark.parametrize(
    "field,value",
    [
        ("basic_profile.risk_tolerance", "moderate"),
        ("basic_profile.goals", []),
        ("financial_profile.holdings", []),
        ("financial_profile.liabilities", []),
        ("financial_profile.policy_benefits", []),
    ],
)
def test_unsupported_profile_field(field, value):
    result = resolve_processed_information(
        make_processed(field=field, value=value)
    )

    assert result["status"] == "needs_clarification"
    assert result["reason"] == "unsupported_profile_field"


# 12. Extraction method independence

@pytest.mark.parametrize("method", ["rule", "llm"])
def test_verified_extraction_method(method):
    result = resolve_processed_information(
        make_processed(
            field="basic_profile.household_size",
            value=1,
            method=method,
        )
    )

    assert result["status"] == "profile_candidate"


# 13. Decision priority

def test_other_subject_has_priority():
    result = resolve_processed_information(
        make_processed(
            subject="other",
            evidence_status="unverified",
        )
    )

    assert result["status"] == "ignored"
    assert result["reason"] == "other_subject"


def test_question_has_priority():
    result = resolve_processed_information(
        make_processed(
            assertion="question",
            evidence_status="unverified",
        )
    )

    assert result["status"] == "ignored"
    assert result["reason"] == "not_asserted_fact"


def test_unknown_subject_blocks_hypothetical():
    result = resolve_processed_information(
        make_processed(
            subject="unknown",
            context="hypothetical",
        )
    )

    assert result["status"] == "needs_clarification"


# 14. Batch processing

def test_batch_resolution():
    candidates = [
        make_processed(),
        make_processed(
            field="basic_profile.household_size",
            value=1,
        ),
        make_processed(
            value=28,
            subject="other",
        ),
        make_processed(
            value=30,
            context="hypothetical",
        ),
        make_processed(
            evidence_status="unverified",
        ),
    ]

    results = resolve_processed_candidates(candidates)

    assert [item["status"] for item in results] == [
        "consultation_only",
        "profile_candidate",
        "ignored",
        "temporary_only",
        "needs_clarification",
    ]


def test_empty_batch():
    assert resolve_processed_candidates([]) == []


def test_original_not_modified():
    processed = make_processed()
    original = deepcopy(processed)

    resolve_processed_information(processed)

    assert processed == original


def test_result_information_is_independent():
    processed = make_processed()

    result = resolve_processed_information(processed)

    result["information"]["value"] = 30

    assert processed["information"]["value"] == 26


# 15. Profile allowlist

def test_profile_candidate_allowlist_size():
    assert len(PROFILE_CANDIDATE_FIELDS) == 16


def test_age_not_in_profile_allowlist():
    assert "basic_profile.age" not in PROFILE_CANDIDATE_FIELDS


@pytest.mark.parametrize(
    "field",
    [
        "basic_profile.goals",
        "financial_profile.holdings",
        "financial_profile.liabilities",
        "financial_profile.policy_benefits",
    ],
)
def test_complex_records_not_in_allowlist(field):
    assert field not in PROFILE_CANDIDATE_FIELDS
