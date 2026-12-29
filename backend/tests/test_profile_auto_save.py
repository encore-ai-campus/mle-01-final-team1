from copy import deepcopy
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import (
    Column, Date, DateTime, Integer, JSON,
    MetaData, String, Table, Uuid,
    create_engine, select,
)
from sqlalchemy.orm import sessionmaker

from agent.profile import profile_approval_service as module


BASIC = "basic_profile"
FINANCIAL = "financial_profile"

INCOME = f"{FINANCIAL}.monthly_net_income_krw"
ASSETS = f"{FINANCIAL}.total_assets_krw"
AVAILABLE = f"{FINANCIAL}.available_assets_krw"
SIDO = f"{BASIC}.region_sido"
BIRTH = f"{BASIC}.birth_date"


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://")
    metadata = MetaData()

    basic = Table(
        "basic_profiles", metadata,
        Column("user_id", Uuid, primary_key=True),
        Column("version", Integer, nullable=False),
        Column("snapshot_at", DateTime),
        Column("region_sido", String),
        Column("region_sigungu", String),
        Column("birth_date", Date),
    )

    financial = Table(
        "financial_profiles", metadata,
        Column("user_id", Uuid, primary_key=True),
        Column("version", Integer, nullable=False),
        Column("snapshot_at", DateTime),
        Column("monthly_net_income_krw", Integer),
        Column("total_assets_krw", Integer),
        Column("available_assets_krw", Integer),
        Column("total_debt_krw", Integer),
        Column("monthly_debt_payment_krw", Integer),
    )

    changes = Table(
        "profile_change_requests", metadata,
        Column("change_id", Uuid, primary_key=True),
        Column("user_id", Uuid),
        Column("domain", String),
        Column("field_name", String),
        Column("operation", String),
        Column("proposed_value", JSON),
        Column("expected_version", Integer),
        Column("status", String),
        Column("resolved_at", DateTime),
        Column("source_change_id", String),
    )

    users = Table(
        "users", metadata,
        Column("id", Uuid, primary_key=True),
    )

    metadata.create_all(engine)

    monkeypatch.setattr(module, "users", lambda: users)

    monkeypatch.setattr(
        module, "SessionLocal", sessionmaker(bind=engine)
    )
    monkeypatch.setattr(module, "basic_profiles", lambda: basic)
    monkeypatch.setattr(module, "financial_profiles", lambda: financial)
    monkeypatch.setattr(module, "change_requests", lambda: changes)

    owner = uuid4()

    with engine.begin() as conn:
        conn.execute(users.insert().values(id=owner))

    yield {
        "users": users,
        "engine": engine,
        "basic": basic,
        "financial": financial,
        "changes": changes,
        "owner": owner,
        "service": module.ProfileApprovalService(owner),
    }

    engine.dispose()


def seed(db, domain="financial", **values):
    with db["engine"].begin() as conn:
        conn.execute(
            db[domain].insert().values(
                user_id=db["owner"],
                **values,
            )
        )


def read_row(db, domain="financial"):
    table = db[domain]

    with db["engine"].connect() as conn:
        return conn.execute(
            select(table).where(
                table.c.user_id == db["owner"]
            )
        ).mappings().one_or_none()


def audits(db):
    with db["engine"].connect() as conn:
        return conn.execute(
            select(db["changes"])
        ).mappings().all()


def decision(field, value, previous=None, action=None):
    if action is None:
        action = (
            "create" if previous is None
            else "unchanged" if previous == value
            else "update"
        )

    return {
        "field": field,
        "action": action,
        "value": value,
        "previous_value": previous,
    }


def snapshot(db, domain, version, **values):
    return {
        "user_id": str(db["owner"]),
        "profiles": {domain: values},
        "versions": {domain: version},
    }


# 1. Create new profile row

def test_create_profile(db):
    result = db["service"].save_validated_profile_fields(
        [decision(INCOME, 3000000)],
        snapshot(db, FINANCIAL, None, monthly_net_income_krw=None),
    )

    assert result["status"] == "saved"
    assert result["fields"][0]["status"] == "saved"
    assert result["new_versions"][FINANCIAL] == 1

    row = read_row(db)

    assert row["monthly_net_income_krw"] == 3000000
    assert row["version"] == 1

    history = audits(db)

    assert len(history) == 1
    assert history[0]["operation"] == "create"


# 2. Fill NULL field in existing row

def test_fill_null_field(db):
    seed(db, version=3, monthly_net_income_krw=None)

    result = db["service"].save_validated_profile_fields(
        [decision(INCOME, 3000000)],
        snapshot(db, FINANCIAL, 3, monthly_net_income_krw=None),
    )

    assert result["fields"][0]["status"] == "saved"
    assert read_row(db)["version"] == 4
    assert audits(db)[0]["operation"] == "update"


# 3. Update existing value

def test_update_profile(db):
    seed(db, version=2, monthly_net_income_krw=2500000)

    result = db["service"].save_validated_profile_fields(
        [decision(INCOME, 3000000, 2500000)],
        snapshot(db, FINANCIAL, 2, monthly_net_income_krw=2500000),
    )

    assert result["fields"][0] == {
        "field": INCOME,
        "status": "updated",
        "value": 3000000,
        "previous_value": 2500000,
    }

    assert read_row(db)["monthly_net_income_krw"] == 3000000
    assert read_row(db)["version"] == 3


# 4. Same value does not create another write

def test_unchanged_profile(db):
    seed(db, version=2, monthly_net_income_krw=3000000)

    result = db["service"].save_validated_profile_fields(
        [decision(INCOME, 3000000, 3000000)],
        snapshot(db, FINANCIAL, 2, monthly_net_income_krw=3000000),
    )

    assert result["status"] == "unchanged"
    assert result["fields"][0]["status"] == "unchanged"
    assert read_row(db)["version"] == 2
    assert audits(db) == []


# 5. Multiple fields increase version once

def test_multiple_fields(db):
    seed(
        db, version=2,
        monthly_net_income_krw=2000000,
        total_assets_krw=10000000,
    )

    db["service"].save_validated_profile_fields(
        [
            decision(INCOME, 3000000, 2000000),
            decision(ASSETS, 20000000, 10000000),
        ],
        snapshot(db, 
            FINANCIAL, 2,
            monthly_net_income_krw=2000000,
            total_assets_krw=10000000,
            available_assets_krw=None,
        ),
    )

    row = read_row(db)

    assert row["version"] == 3
    assert row["monthly_net_income_krw"] == 3000000
    assert row["total_assets_krw"] == 20000000
    assert len(audits(db)) == 2


# 6. Both domains in one transaction

def test_both_domains(db):
    result = db["service"].save_validated_profile_fields(
        [
            decision(SIDO, "서울특별시"),
            decision(INCOME, 3000000),
        ],
        {
            "user_id": str(db["owner"]),
            "profiles": {
                BASIC: {"region_sido": None, "region_sigungu": None},
                FINANCIAL: {"monthly_net_income_krw": None},
            },
            "versions": {BASIC: None, FINANCIAL: None},
        },
    )

    assert result["new_versions"] == {
        BASIC: 1, FINANCIAL: 1,
    }

    assert read_row(db, "basic")["region_sido"] == "서울특별시"
    assert read_row(db)["monthly_net_income_krw"] == 3000000
    assert len(audits(db)) == 2


# 7. Reject stale version

def test_version_conflict(db):
    seed(db, version=3, monthly_net_income_krw=2500000)

    with pytest.raises(ValueError, match="version conflict"):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, 3000000, 2500000)],
            snapshot(db, FINANCIAL, 2, monthly_net_income_krw=2500000),
        )

    assert read_row(db)["version"] == 3
    assert read_row(db)["monthly_net_income_krw"] == 2500000
    assert audits(db) == []


# 8. Reject row created after snapshot

def test_two_requests_from_same_snapshot_commit_one_audit(db):
    seed(db, version=3, monthly_net_income_krw=2500000)
    original = snapshot(db, FINANCIAL, 3, monthly_net_income_krw=2500000)
    first, stale = (module.ProfileApprovalService(db["owner"]) for _ in range(2))
    first.save_validated_profile_fields([decision(INCOME, 3100000, 2500000)], deepcopy(original))
    with pytest.raises(ValueError, match="version conflict"):
        stale.save_validated_profile_fields([decision(INCOME, 2800000, 2500000)], original)
    row = read_row(db)
    assert (row["version"], row["monthly_net_income_krw"]) == (4, 3100000)
    assert len(audits(db)) == 1
    assert audits(db)[0]["expected_version"] == 3


def test_row_created_after_snapshot(db):
    seed(db, version=1, monthly_net_income_krw=2500000)

    with pytest.raises(ValueError, match="version conflict"):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, 3000000)],
            snapshot(db, FINANCIAL, None, monthly_net_income_krw=None),
        )

    assert read_row(db)["monthly_net_income_krw"] == 2500000
    assert audits(db) == []


# 9. Detect related field change

def test_related_field_conflict(db):
    seed(
        db, version=2,
        total_assets_krw=10000000,
        available_assets_krw=5000000,
    )

    with pytest.raises(ValueError, match="snapshot conflict"):
        db["service"].save_validated_profile_fields(
            [decision(AVAILABLE, 6000000, 5000000)],
            snapshot(db, 
                FINANCIAL, 2,
                total_assets_krw=8000000,
                available_assets_krw=5000000,
            ),
        )

    assert read_row(db)["available_assets_krw"] == 5000000
    assert audits(db) == []


# 10. Unsupported fields

@pytest.mark.parametrize("field", [
    "basic_profile.age",
    "basic_profile.goals",
    "basic_profile.risk_tolerance",
    "financial_profile.holdings",
    "financial_profile.version",
])
def test_unsupported_field(db, field):
    with pytest.raises(ValueError):
        db["service"].save_validated_profile_fields(
            [decision(field, 100)],
            {"user_id": str(db["owner"]), "profiles": {}, "versions": {}},
        )

    assert audits(db) == []


# 11. Invalid amounts

@pytest.mark.parametrize("value", [-1, True, "3000000", None])
def test_invalid_amount(db, value):
    with pytest.raises(ValueError):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, value)],
            snapshot(db, FINANCIAL, None, monthly_net_income_krw=None),
        )

    assert read_row(db) is None


# 12. Reject missing snapshot

def test_missing_snapshot(db):
    with pytest.raises(ValueError, match="Missing profile snapshot"):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, 3000000)],
            {"user_id": str(db["owner"]), "profiles": {}, "versions": {}},
        )


# 13. Reject incorrect previous value

def test_baseline_mismatch(db):
    with pytest.raises(ValueError, match="baseline mismatch"):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, 3000000, 1000000)],
            snapshot(db, FINANCIAL, 2, monthly_net_income_krw=2000000),
        )


# 14. Reject incorrect action

def test_invalid_action(db):
    with pytest.raises(ValueError, match="Invalid profile change decision"):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, 3000000, 2000000, action="create")],
            snapshot(db, FINANCIAL, 2, monthly_net_income_krw=2000000),
        )


# 15. Duplicate values are saved once

def test_duplicate_values(db):
    item = decision(INCOME, 3000000)

    result = db["service"].save_validated_profile_fields(
        [item, deepcopy(item)],
        snapshot(db, FINANCIAL, None, monthly_net_income_krw=None),
    )

    assert len(result["fields"]) == 1
    assert len(audits(db)) == 1


# 16. Conflicting values are rejected

def test_conflicting_values(db):
    with pytest.raises(ValueError, match="Conflicting profile values"):
        db["service"].save_validated_profile_fields(
            [
                decision(INCOME, 3000000),
                decision(INCOME, 4000000),
            ],
            snapshot(db, FINANCIAL, None, monthly_net_income_krw=None),
        )

    assert read_row(db) is None


# 17. Date conversion

def test_birth_date_create(db):
    db["service"].save_validated_profile_fields(
        [decision(BIRTH, "2000-01-01")],
        snapshot(db, BASIC, None, birth_date=None),
    )

    assert read_row(db, "basic")["birth_date"] == date(2000, 1, 1)
    assert audits(db)[0]["proposed_value"] == "2000-01-01"


def test_birth_date_update(db):
    seed(db, "basic", version=2, birth_date=date(2000, 1, 1))

    db["service"].save_validated_profile_fields(
        [decision(BIRTH, "2000-02-01", "2000-01-01")],
        snapshot(db, BASIC, 2, birth_date=date(2000, 1, 1)),
    )

    assert read_row(db, "basic")["birth_date"] == date(2000, 2, 1)


# 18. Audit metadata

def test_audit_metadata(db):
    seed(db, version=2, monthly_net_income_krw=2000000)

    db["service"].save_validated_profile_fields(
        [decision(INCOME, 3000000, 2000000)],
        snapshot(db, FINANCIAL, 2, monthly_net_income_krw=2000000),
    )

    history = audits(db)[0]

    assert history["user_id"] == db["owner"]
    assert history["domain"] == "financial"
    assert history["field_name"] == "monthly_net_income_krw"
    assert history["expected_version"] == 2
    assert history["status"] == "approved"
    assert history["source_change_id"].startswith("auto_profile_")
    assert history["resolved_at"] is not None


# 19. Roll back both domains on failure

def test_atomic_rollback(db):
    seed(db, version=3, monthly_net_income_krw=2000000)

    with pytest.raises(ValueError, match="version conflict"):
        db["service"].save_validated_profile_fields(
            [
                decision(SIDO, "서울특별시"),
                decision(INCOME, 3000000, 2000000),
            ],
            {
                "user_id": str(db["owner"]),
                "profiles": {
                    BASIC: {"region_sido": None, "region_sigungu": None},
                    FINANCIAL: {"monthly_net_income_krw": 2000000},
                },
                "versions": {BASIC: None, FINANCIAL: 2},
            },
        )

    assert read_row(db, "basic") is None
    assert read_row(db)["monthly_net_income_krw"] == 2000000
    assert audits(db) == []


# 20. Owner isolation

def test_owner_isolation(db):
    other_user = uuid4()

    with db["engine"].begin() as conn:
        conn.execute(
            db["financial"].insert().values(
                user_id=other_user,
                version=1,
                monthly_net_income_krw=9000000,
            )
        )

    db["service"].save_validated_profile_fields(
        [decision(INCOME, 3000000)],
        snapshot(db, FINANCIAL, None, monthly_net_income_krw=None),
    )

    with db["engine"].connect() as conn:
        other_income = conn.scalar(
            select(db["financial"].c.monthly_net_income_krw)
            .where(db["financial"].c.user_id == other_user)
        )

    assert other_income == 9000000
    assert read_row(db)["monthly_net_income_krw"] == 3000000


# 21. Non-persistable decisions

@pytest.mark.parametrize("action", ["blocked", "not_applicable"])
def test_skip_non_persistable(db, action):
    result = db["service"].save_validated_profile_fields(
        [{"field": INCOME, "action": action}],
        {"user_id": str(db["owner"]), "profiles": {}, "versions": {}},
    )

    assert result["fields"] == []
    assert read_row(db) is None
    assert audits(db) == []


# 22. Empty decisions

def test_empty_decisions(db):
    result = db["service"].save_validated_profile_fields(
        [],
        {"user_id": str(db["owner"]), "profiles": {}, "versions": {}},
    )

    assert result == {
        "status": "unchanged",
        "fields": [],
        "new_versions": {},
    }


# 23. Inputs remain unchanged

def test_input_preservation(db):
    decisions = [decision(INCOME, 3000000)]
    baseline = snapshot(db, 
        FINANCIAL, None, monthly_net_income_krw=None
    )

    original_decisions = deepcopy(decisions)
    original_baseline = deepcopy(baseline)

    db["service"].save_validated_profile_fields(
        decisions, baseline
    )

    assert decisions == original_decisions
    assert baseline == original_baseline



# Snapshot ownership validation

@pytest.mark.parametrize("owner_type", [
    "different_user",
    "missing",
    "null",
    "invalid",
    "empty",
])
def test_snapshot_owner_mismatch(db, owner_type):
    baseline = snapshot(
        db, FINANCIAL, None,
        monthly_net_income_krw=None,
    )

    if owner_type == "different_user":
        baseline["user_id"] = str(uuid4())
    elif owner_type == "missing":
        baseline.pop("user_id")
    elif owner_type == "null":
        baseline["user_id"] = None
    elif owner_type == "invalid":
        baseline["user_id"] = "invalid-user"
    elif owner_type == "empty":
        baseline["user_id"] = ""

    with pytest.raises(ValueError, match="snapshot owner mismatch"):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, 3000000)],
            baseline,
        )

    assert read_row(db) is None
    assert audits(db) == []


def test_valid_snapshot_owner(db):
    baseline = snapshot(
        db, FINANCIAL, None,
        monthly_net_income_krw=None,
    )

    result = db["service"].save_validated_profile_fields(
        [decision(INCOME, 3000000)],
        baseline,
    )

    assert result["status"] == "saved"
    assert read_row(db)["monthly_net_income_krw"] == 3000000
    assert audits(db)[0]["user_id"] == db["owner"]


def test_owner_mismatch_preserves_existing_profile(db):
    seed(db, version=2, monthly_net_income_krw=2500000)

    baseline = snapshot(
        db, FINANCIAL, 2,
        monthly_net_income_krw=2500000,
    )

    baseline["user_id"] = str(uuid4())

    with pytest.raises(ValueError, match="snapshot owner mismatch"):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, 3000000, 2500000)],
            baseline,
        )

    row = read_row(db)

    assert row["monthly_net_income_krw"] == 2500000
    assert row["version"] == 2
    assert audits(db) == []



# Authenticated user locking

def test_auto_save_rejects_missing_user(db):
    with db["engine"].begin() as conn:
        conn.execute(
            db["users"].delete().where(
                db["users"].c.id == db["owner"]
            )
        )

    with pytest.raises(ValueError, match="Authenticated user not found"):
        db["service"].save_validated_profile_fields(
            [decision(INCOME, 3000000)],
            snapshot(
                db, FINANCIAL, None,
                monthly_net_income_krw=None,
            ),
        )

    assert read_row(db) is None
    assert audits(db) == []


def test_auto_save_existing_user(db):
    result = db["service"].save_validated_profile_fields(
        [decision(INCOME, 3000000)],
        snapshot(
            db, FINANCIAL, None,
            monthly_net_income_krw=None,
        ),
    )

    assert result["status"] == "saved"
    assert read_row(db)["monthly_net_income_krw"] == 3000000
    assert len(audits(db)) == 1



# Related field snapshot and consistency validation

def test_missing_related_asset_snapshot(db):
    with pytest.raises(
        ValueError,
        match="Missing related profile snapshot",
    ):
        db["service"].save_validated_profile_fields(
            [decision(ASSETS, 10000000)],
            snapshot(
                db, FINANCIAL, None,
                total_assets_krw=None,
            ),
        )

    assert read_row(db) is None
    assert audits(db) == []


def test_missing_related_region_snapshot(db):
    with pytest.raises(
        ValueError,
        match="Missing related profile snapshot",
    ):
        db["service"].save_validated_profile_fields(
            [decision(SIDO, "서울특별시")],
            snapshot(
                db, BASIC, None,
                region_sido=None,
            ),
        )

    assert audits(db) == []


@pytest.mark.parametrize("total, available", [
    (10000000, 20000000),
    (0, 1000000),
    (10000000, 10000001),
])
def test_inconsistent_asset_values(db, total, available):
    with pytest.raises(
        ValueError,
        match="available_assets_exceed_total_assets",
    ):
        db["service"].save_validated_profile_fields(
            [
                decision(ASSETS, total),
                decision(
                    "financial_profile.available_assets_krw",
                    available,
                ),
            ],
            snapshot(
                db, FINANCIAL, None,
                total_assets_krw=None,
                available_assets_krw=None,
            ),
        )

    assert read_row(db) is None
    assert audits(db) == []


@pytest.mark.parametrize("total, available", [
    (10000000, 5000000),
    (10000000, 10000000),
    (0, 0),
])
def test_consistent_asset_values(db, total, available):
    result = db["service"].save_validated_profile_fields(
        [
            decision(ASSETS, total),
            decision(
                "financial_profile.available_assets_krw",
                available,
            ),
        ],
        snapshot(
            db, FINANCIAL, None,
            total_assets_krw=None,
            available_assets_krw=None,
        ),
    )

    assert result["status"] == "saved"

    row = read_row(db)

    assert row["total_assets_krw"] == total
    assert row["available_assets_krw"] == available
    assert len(audits(db)) == 2


def test_asset_conflict_with_existing_profile(db):
    seed(
        db, version=2,
        total_assets_krw=10000000,
        available_assets_krw=5000000,
    )

    with pytest.raises(
        ValueError,
        match="available_assets_exceed_total_assets",
    ):
        db["service"].save_validated_profile_fields(
            [decision(ASSETS, 3000000, 10000000)],
            snapshot(
                db, FINANCIAL, 2,
                total_assets_krw=10000000,
                available_assets_krw=5000000,
            ),
        )

    row = read_row(db)

    assert row["total_assets_krw"] == 10000000
    assert row["available_assets_krw"] == 5000000
    assert row["version"] == 2
    assert audits(db) == []


def test_available_assets_with_unknown_total(db):
    result = db["service"].save_validated_profile_fields(
        [
            decision(
                "financial_profile.available_assets_krw",
                5000000,
            ),
        ],
        snapshot(
            db, FINANCIAL, None,
            total_assets_krw=None,
            available_assets_krw=None,
        ),
    )

    assert result["status"] == "saved"
    assert read_row(db)["available_assets_krw"] == 5000000
    assert read_row(db)["total_assets_krw"] is None



# Final consistency validation

DEBT = f"{FINANCIAL}.total_debt_krw"
PAYMENT = f"{FINANCIAL}.monthly_debt_payment_krw"
SIGUNGU = f"{BASIC}.region_sigungu"

TEST_AS_OF = date(2026, 12, 15)

TEST_CODEBOOK = {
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


@pytest.mark.parametrize("debt,payment", [
    (0, 300000),
    (0, 1),
])
def test_inconsistent_debt_values(db, debt, payment):
    with pytest.raises(
        ValueError,
        match="debt_payment_without_total_debt",
    ):
        db["service"].save_validated_profile_fields(
            [
                decision(DEBT, debt),
                decision(PAYMENT, payment),
            ],
            snapshot(
                db, FINANCIAL, None,
                total_debt_krw=None,
                monthly_debt_payment_krw=None,
            ),
        )

    assert read_row(db) is None
    assert audits(db) == []


@pytest.mark.parametrize("debt,payment", [
    (0, 0),
    (10000000, 300000),
    (10000000, 0),
])
def test_consistent_debt_values(db, debt, payment):
    result = db["service"].save_validated_profile_fields(
        [
            decision(DEBT, debt),
            decision(PAYMENT, payment),
        ],
        snapshot(
            db, FINANCIAL, None,
            total_debt_krw=None,
            monthly_debt_payment_krw=None,
        ),
    )

    assert result["status"] == "saved"
    assert read_row(db)["total_debt_krw"] == debt
    assert read_row(db)["monthly_debt_payment_krw"] == payment
    assert len(audits(db)) == 2


def test_debt_conflict_with_existing_profile(db):
    seed(
        db, version=2,
        total_debt_krw=10000000,
        monthly_debt_payment_krw=300000,
    )

    with pytest.raises(
        ValueError,
        match="debt_payment_without_total_debt",
    ):
        db["service"].save_validated_profile_fields(
            [decision(DEBT, 0, 10000000)],
            snapshot(
                db, FINANCIAL, 2,
                total_debt_krw=10000000,
                monthly_debt_payment_krw=300000,
            ),
        )

    assert read_row(db)["total_debt_krw"] == 10000000
    assert read_row(db)["version"] == 2
    assert audits(db) == []


@pytest.mark.parametrize("sido,sigungu", [
    ("서울특별시", "수원시"),
    ("경기도", "마포구"),
])
def test_inconsistent_region_pair(db, sido, sigungu):
    with pytest.raises(ValueError, match="region_mismatch"):
        db["service"].save_validated_profile_fields(
            [
                decision(SIDO, sido),
                decision(SIGUNGU, sigungu),
            ],
            snapshot(
                db, BASIC, None,
                region_sido=None,
                region_sigungu=None,
            ),
            codebook=TEST_CODEBOOK,
        )

    assert read_row(db, "basic") is None
    assert audits(db) == []


@pytest.mark.parametrize("sido,sigungu", [
    ("서울특별시", "마포구"),
    ("경기도", "수원시"),
])
def test_consistent_region_pair(db, sido, sigungu):
    result = db["service"].save_validated_profile_fields(
        [
            decision(SIDO, sido),
            decision(SIGUNGU, sigungu),
        ],
        snapshot(
            db, BASIC, None,
            region_sido=None,
            region_sigungu=None,
        ),
        codebook=TEST_CODEBOOK,
    )

    assert result["status"] == "saved"
    assert read_row(db, "basic")["region_sido"] == sido
    assert read_row(db, "basic")["region_sigungu"] == sigungu


def test_region_without_codebook(db):
    with pytest.raises(ValueError, match="region_not_verified"):
        db["service"].save_validated_profile_fields(
            [
                decision(SIDO, "서울특별시"),
                decision(SIGUNGU, "마포구"),
            ],
            snapshot(
                db, BASIC, None,
                region_sido=None,
                region_sigungu=None,
            ),
        )

    assert read_row(db, "basic") is None
    assert audits(db) == []


@pytest.mark.parametrize("birth_date", [
    "2026-12-16",
    "2030-01-01",
])
def test_future_birth_date_rejected(db, birth_date):
    with pytest.raises(ValueError, match="invalid_birth_date"):
        db["service"].save_validated_profile_fields(
            [decision(BIRTH, birth_date)],
            snapshot(db, BASIC, None, birth_date=None),
            as_of=TEST_AS_OF,
        )

    assert read_row(db, "basic") is None
    assert audits(db) == []


def test_consistency_failure_rolls_back_both_domains(db):
    with pytest.raises(
        ValueError,
        match="debt_payment_without_total_debt",
    ):
        db["service"].save_validated_profile_fields(
            [
                decision(BIRTH, "2000-01-01"),
                decision(DEBT, 0),
                decision(PAYMENT, 300000),
            ],
            {
                "user_id": str(db["owner"]),
                "profiles": {
                    BASIC: {"birth_date": None},
                    FINANCIAL: {
                        "total_debt_krw": None,
                        "monthly_debt_payment_krw": None,
                    },
                },
                "versions": {
                    BASIC: None,
                    FINANCIAL: None,
                },
            },
            as_of=TEST_AS_OF,
        )

    assert read_row(db, "basic") is None
    assert read_row(db) is None
    assert audits(db) == []
