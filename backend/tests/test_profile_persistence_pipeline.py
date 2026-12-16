from copy import deepcopy
from datetime import date

import pytest

from agent.profile.profile_persistence_pipeline import (
    run_profile_persistence_pipeline,
)


AS_OF = date(2026, 12, 15)

INCOME = "financial_profile.monthly_net_income_krw"
TOTAL_ASSETS = "financial_profile.total_assets_krw"
AVAILABLE_ASSETS = "financial_profile.available_assets_krw"
TOTAL_DEBT = "financial_profile.total_debt_krw"
MONTHLY_DEBT_PAYMENT = "financial_profile.monthly_debt_payment_krw"
SIDO = "basic_profile.region_sido"
SIGUNGU = "basic_profile.region_sigungu"
BIRTH_DATE = "basic_profile.birth_date"
AGE = "basic_profile.age"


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


class FakeProfileDB:
    def __init__(self, values=None, fail=False):
        self.values = values or {}
        self.fail = fail
        self.calls = []

    def get_profile_fields(self, fields):
        self.calls.append(list(fields))

        if self.fail:
            raise RuntimeError("Database unavailable")

        result = {}

        for field in fields:
            if field not in self.values:
                continue

            domain, name = field.split(".", 1)

            result.setdefault(domain, {})[name] = deepcopy(
                self.values[field]
            )

        return result


def run(candidates, db, codebook=CODEBOOK):
    return run_profile_persistence_pipeline(
        candidates,
        db.get_profile_fields,
        as_of=AS_OF,
        codebook=codebook,
    )


# 1. Normal persistence candidates

@pytest.mark.parametrize("existing", [None, 2500000, 3000000])
def test_normal_income(existing):
    db = FakeProfileDB({INCOME: existing})

    result = run([candidate(INCOME, 3000000)], db)

    assert result["candidates"][0]["status"] == "profile_candidate"
    assert len(db.calls) == 1
    assert db.calls[0] == [INCOME]


# 2. Related fields are read together

@pytest.mark.parametrize(
    "field,value,related,related_value",
    [
        (AVAILABLE_ASSETS, 5000000, TOTAL_ASSETS, 10000000),
        (TOTAL_ASSETS, 10000000, AVAILABLE_ASSETS, 5000000),
        (TOTAL_DEBT, 10000000, MONTHLY_DEBT_PAYMENT, 300000),
        (MONTHLY_DEBT_PAYMENT, 300000, TOTAL_DEBT, 10000000),
        (SIDO, "서울특별시", SIGUNGU, "마포구"),
        (SIGUNGU, "마포구", SIDO, "서울특별시"),
    ],
)
def test_related_reads(field, value, related, related_value):
    db = FakeProfileDB({
        field: None,
        related: related_value,
    })

    result = run([candidate(field, value)], db)

    assert result["candidates"][0]["status"] == "profile_candidate"
    assert len(db.calls) == 1
    assert set(db.calls[0]) == {field, related}


# 3. Database failure

def test_database_failure():
    db = FakeProfileDB(fail=True)

    result = run([candidate(INCOME, 3000000)], db)

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["candidates"][0]["reason"] == (
        "required_profile_read_unavailable"
    )
    assert result["observations"][0]["status"] == "failed"


def test_missing_database_field():
    db = FakeProfileDB()

    result = run([candidate(INCOME, 3000000)], db)

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["observations"][0]["status"] == "not_loaded"


def test_missing_related_field():
    db = FakeProfileDB({AVAILABLE_ASSETS: None})

    result = run([
        candidate(AVAILABLE_ASSETS, 5000000)
    ], db)

    assert result["candidates"][0]["status"] == "needs_clarification"


def test_confirmed_missing_related_field():
    db = FakeProfileDB({
        AVAILABLE_ASSETS: None,
        TOTAL_ASSETS: None,
    })

    result = run([
        candidate(AVAILABLE_ASSETS, 5000000)
    ], db)

    assert result["candidates"][0]["status"] == "profile_candidate"


# 4. Conflicting candidates

def test_conflicting_income_candidates():
    db = FakeProfileDB({INCOME: 2000000})

    result = run([
        candidate(INCOME, 2500000),
        candidate(INCOME, 3000000),
    ], db)

    assert all(
        item["status"] == "needs_clarification"
        for item in result["candidates"]
    )
    assert db.calls == []


def test_duplicate_candidates():
    db = FakeProfileDB({INCOME: 2500000})

    result = run([
        candidate(INCOME, 3000000),
        candidate(INCOME, 3000000),
    ], db)

    statuses = [
        item["status"]
        for item in result["candidates"]
    ]

    assert statuses.count("profile_candidate") == 1
    assert statuses.count("ignored") == 1
    assert len(db.calls) == 1


# 5. Cross-field consistency

@pytest.mark.parametrize(
    "field,value,related,related_value,reason",
    [
        (
            AVAILABLE_ASSETS, 10000000,
            TOTAL_ASSETS, 5000000,
            "available_assets_exceed_total_assets",
        ),
        (
            MONTHLY_DEBT_PAYMENT, 300000,
            TOTAL_DEBT, 0,
            "debt_payment_without_total_debt",
        ),
        (
            SIDO, "경기도",
            SIGUNGU, "마포구",
            "region_mismatch",
        ),
    ],
)
def test_cross_field_conflict(
    field, value, related, related_value, reason
):
    db = FakeProfileDB({
        field: None,
        related: related_value,
    })

    result = run([candidate(field, value)], db)

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["candidates"][0]["reason"] == reason


def test_birth_date_age_conflict():
    db = FakeProfileDB({BIRTH_DATE: None})

    result = run([
        candidate(BIRTH_DATE, "2000-03-15"),
        candidate(AGE, 30, "consultation_only", "self_reported_age"),
    ], db)

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["candidates"][0]["reason"] == "birth_date_age_mismatch"
    assert result["candidates"][1]["status"] == "consultation_only"


def test_future_birth_date():
    db = FakeProfileDB({BIRTH_DATE: None})

    result = run([
        candidate(BIRTH_DATE, "2030-01-01")
    ], db)

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["candidates"][0]["reason"] == "invalid_birth_date"


def test_unverified_region():
    db = FakeProfileDB({
        SIDO: "서울특별시",
        SIGUNGU: None,
    })

    result = run([
        candidate(SIGUNGU, "마포구")
    ], db, codebook=None)

    assert result["candidates"][0]["reason"] == "region_not_verified"


# 6. Independent candidates

def test_independent_candidate_preserved():
    db = FakeProfileDB({
        TOTAL_ASSETS: 5000000,
        AVAILABLE_ASSETS: 3000000,
        INCOME: 2500000,
    })

    result = run([
        candidate(AVAILABLE_ASSETS, 10000000),
        candidate(INCOME, 3000000),
    ], db)

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["candidates"][1]["status"] == "profile_candidate"
    assert len(db.calls) == 1


def test_consistent_simultaneous_region_update():
    db = FakeProfileDB({
        SIDO: "서울특별시",
        SIGUNGU: "마포구",
    })

    result = run([
        candidate(SIDO, "경기도"),
        candidate(SIGUNGU, "수원시"),
    ], db)

    assert all(
        item["status"] == "profile_candidate"
        for item in result["candidates"]
    )


# 7. Non-persistent information

@pytest.mark.parametrize(
    "status",
    [
        "consultation_only",
        "temporary_only",
        "ignored",
        "needs_clarification",
    ],
)
def test_non_profile_candidate(status):
    db = FakeProfileDB()
    item = candidate(INCOME, 3000000, status)

    result = run([item], db)

    assert result["candidates"] == [item]
    assert result["observations"] == []
    assert db.calls == []


# 8. Input preservation

def test_input_preservation():
    candidates = [candidate(INCOME, 3000000)]
    values = {INCOME: 2500000}
    db = FakeProfileDB(values)

    original_candidates = deepcopy(candidates)
    original_values = deepcopy(values)
    original_codebook = deepcopy(CODEBOOK)

    run(candidates, db)

    assert candidates == original_candidates
    assert db.values == original_values
    assert CODEBOOK == original_codebook


def test_empty_candidates():
    db = FakeProfileDB()

    assert run([], db) == {
        "candidates": [],
        "observations": [],
        "decisions": [],
    }
    assert db.calls == []


def test_invalid_reference_date():
    db = FakeProfileDB()

    with pytest.raises(ValueError):
        run_profile_persistence_pipeline(
            [],
            db.get_profile_fields,
            as_of="2026-12-15",
        )

    assert db.calls == []



# Unresolved income pipeline integration

ANNUAL_INCOME = "financial_profile.annual_gross_income_krw"

UNRESOLVED_INCOME = {
    "type": "income",
    "period": "monthly",
    "raw_amount": "300만원",
    "amount_krw": 3000000,
    "tax_basis": "unknown",
    "quote": "월급은 300만원",
    "method": "rule",
    "turn_id": "turn-1",
    "reason": "unknown_tax_basis",
}


def run_with_unresolved(candidates, db, unresolved):
    return run_profile_persistence_pipeline(
        candidates,
        db.get_profile_fields,
        as_of=AS_OF,
        codebook=CODEBOOK,
        unresolved_income_candidates=unresolved,
    )


@pytest.mark.parametrize("field,value", [
    (INCOME, 3000000),
    (ANNUAL_INCOME, 40000000),
])
def test_pipeline_blocks_unresolved_income(field, value):
    db = FakeProfileDB({field: None})

    result = run_with_unresolved(
        [candidate(field, value)],
        db,
        [UNRESOLVED_INCOME],
    )

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["candidates"][0]["reason"] == "unresolved_income_information"
    assert result["decisions"] == []
    assert result["observations"] == []
    assert db.calls == []


def test_pipeline_blocks_both_income_fields():
    db = FakeProfileDB({
        INCOME: None,
        ANNUAL_INCOME: None,
    })

    result = run_with_unresolved(
        [
            candidate(INCOME, 3000000),
            candidate(ANNUAL_INCOME, 40000000),
        ],
        db,
        [UNRESOLVED_INCOME],
    )

    assert all(
        item["status"] == "needs_clarification"
        for item in result["candidates"]
    )

    assert result["decisions"] == []
    assert db.calls == []


def test_pipeline_preserves_independent_region():
    db = FakeProfileDB({
        INCOME: None,
        SIDO: None,
        SIGUNGU: "마포구",
    })

    result = run_with_unresolved(
        [
            candidate(INCOME, 3000000),
            candidate(SIDO, "서울특별시"),
        ],
        db,
        [UNRESOLVED_INCOME],
    )

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["candidates"][1]["status"] == "profile_candidate"

    assert len(result["decisions"]) == 1
    assert result["decisions"][0]["field"] == SIDO
    assert result["decisions"][0]["action"] == "create"

    assert len(db.calls) == 1
    assert set(db.calls[0]) == {SIDO, SIGUNGU}


def test_pipeline_preserves_independent_assets():
    db = FakeProfileDB({
        INCOME: None,
        TOTAL_ASSETS: 10000000,
        AVAILABLE_ASSETS: 5000000,
    })

    result = run_with_unresolved(
        [
            candidate(INCOME, 3000000),
            candidate(TOTAL_ASSETS, 20000000),
        ],
        db,
        [UNRESOLVED_INCOME],
    )

    assert result["candidates"][0]["status"] == "needs_clarification"
    assert result["candidates"][1]["status"] == "profile_candidate"

    assert len(result["decisions"]) == 1
    assert result["decisions"][0]["field"] == TOTAL_ASSETS
    assert result["decisions"][0]["action"] == "update"

    assert len(db.calls) == 1
    assert set(db.calls[0]) == {TOTAL_ASSETS, AVAILABLE_ASSETS}


@pytest.mark.parametrize("unresolved", [None, []])
def test_pipeline_allows_resolved_income(unresolved):
    db = FakeProfileDB({INCOME: 2500000})

    result = run_with_unresolved(
        [candidate(INCOME, 3000000)],
        db,
        unresolved,
    )

    assert result["candidates"][0]["status"] == "profile_candidate"
    assert len(result["decisions"]) == 1
    assert result["decisions"][0]["action"] == "update"
    assert result["decisions"][0]["previous_value"] == 2500000
    assert result["decisions"][0]["value"] == 3000000
    assert db.calls == [[INCOME]]


def test_pipeline_only_unresolved_income():
    db = FakeProfileDB()

    result = run_with_unresolved(
        [],
        db,
        [UNRESOLVED_INCOME],
    )

    assert result == {
        "candidates": [],
        "observations": [],
        "decisions": [],
    }

    assert db.calls == []


def test_pipeline_preserves_unresolved_inputs():
    db = FakeProfileDB({INCOME: None})

    candidates = [candidate(INCOME, 3000000)]
    unresolved = [deepcopy(UNRESOLVED_INCOME)]

    original_candidates = deepcopy(candidates)
    original_unresolved = deepcopy(unresolved)

    run_with_unresolved(candidates, db, unresolved)

    assert candidates == original_candidates
    assert unresolved == original_unresolved


def test_pipeline_blocked_income_does_not_access_failed_db():
    db = FakeProfileDB(fail=True)

    result = run_with_unresolved(
        [candidate(INCOME, 3000000)],
        db,
        [UNRESOLVED_INCOME],
    )

    assert result["candidates"][0]["reason"] == "unresolved_income_information"
    assert result["decisions"] == []
    assert db.calls == []


# Unresolved related information through persistence pipeline

def test_pipeline_blocks_unresolved_related_information():
    db = FakeProfileDB({
        TOTAL_ASSETS: 10000000,
        AVAILABLE_ASSETS: None,
        INCOME: None,
    })

    result = run([
        candidate(
            TOTAL_ASSETS,
            20000000,
            status="needs_clarification",
            reason="normalization_unresolved",
        ),
        candidate(AVAILABLE_ASSETS, 5000000),
        candidate(INCOME, 3000000),
    ], db)

    candidates = {
        item["information"]["field"]: item
        for item in result["candidates"]
    }

    assert candidates[AVAILABLE_ASSETS]["status"] == (
        "needs_clarification"
    )

    assert candidates[AVAILABLE_ASSETS]["reason"] == (
        "unresolved_related_information"
    )

    assert candidates[INCOME]["status"] == "profile_candidate"

    writable_fields = {
        item["field"]
        for item in result["decisions"]
        if item["action"] in {"create", "update"}
    }

    assert writable_fields == {INCOME}
