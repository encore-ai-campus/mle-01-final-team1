from datetime import date
from unittest.mock import Mock

import pytest
from sqlalchemy.orm import sessionmaker

from agent.profile import profile_db_service as db_module
from agent.profile.profile_persistence_service import (
    ProfilePersistenceService,
)

from test_profile_auto_save import (
    db as db_fixture,
    seed,
    read_row,
    audits,
    INCOME,
)

from test_extraction_pipeline import classify_all


# Re-export the actual fixture; keep its original name for pytest.
db = db_fixture

AS_OF = date(2026, 12, 15)


@pytest.fixture
def service(db, monkeypatch):
    monkeypatch.setattr(
        db_module,
        "SessionLocal",
        sessionmaker(bind=db["engine"]),
    )

    monkeypatch.setattr(
        db_module,
        "TABLES",
        {
            "basic_profile": lambda: db["basic"],
            "financial_profile": lambda: db["financial"],
        },
    )

    return ProfilePersistenceService(db["owner"])


def process(
    service,
    text,
    *,
    allow_save=True,
    classifier=classify_all,
):
    return service.process(
        text,
        turn_id="integration-turn-1",
        classification_model=classifier,
        as_of=AS_OF,
        allow_save=allow_save,
    )


def classify_context(subject="self", context="actual",
                     assertion="statement"):
    def classifier(request):
        return {
            "classifications": [
                {
                    "candidate_id": item["candidate_id"],
                    "subject": subject,
                    "context": context,
                    "assertion": assertion,
                }
                for item in request["candidates"]
            ]
        }

    return classifier


# 1. Actual extraction to database persistence

def test_actual_income_saved(service, db):
    result = process(
        service,
        "세후 월급은 300만원입니다.",
    )

    assert result["status"] == "saved"
    assert read_row(db)["monthly_net_income_krw"] == 3000000
    assert len(audits(db)) == 1


def test_existing_income_updated(service, db):
    seed(
        db,
        version=2,
        monthly_net_income_krw=2500000,
    )

    result = process(
        service,
        "세후 월급은 300만원입니다.",
    )

    assert result["status"] == "saved"
    assert read_row(db)["monthly_net_income_krw"] == 3000000
    assert read_row(db)["version"] == 3
    assert len(audits(db)) == 1


def test_same_income_not_saved_twice(service, db):
    first = process(
        service,
        "세후 월급은 300만원입니다.",
    )

    second = process(
        service,
        "세후 월급은 300만원입니다.",
    )

    assert first["status"] == "saved"
    assert second["status"] == "unchanged"
    assert read_row(db)["version"] == 1
    assert len(audits(db)) == 1


# 2. Information that must not be persisted

@pytest.mark.parametrize("subject,context,assertion", [
    ("other", "actual", "statement"),
    ("self", "hypothetical", "statement"),
    ("self", "consultation", "statement"),
    ("self", "actual", "question"),
    ("self", "actual", "negation"),
    ("self", "actual", "correction"),
    ("unknown", "actual", "statement"),
])
def test_unsafe_context_not_saved(
    service, db, subject, context, assertion
):
    result = process(
        service,
        "세후 월급은 300만원입니다.",
        classifier=classify_context(
            subject, context, assertion
        ),
    )

    assert result["status"] == "not_saved"
    assert read_row(db) is None
    assert audits(db) == []


def test_self_reported_age_not_saved(service, db):
    result = process(
        service,
        "저는 26살입니다.",
    )

    assert result["status"] == "not_saved"
    assert result["persistence"]["candidates"][0]["status"] == (
        "consultation_only"
    )
    assert read_row(db, "basic") is None
    assert audits(db) == []


def test_unresolved_income_not_saved(service, db):
    result = process(
        service,
        "월급은 300만원입니다.",
    )

    assert result["status"] == "not_saved"
    assert result["unresolved_income_candidates"]
    assert read_row(db) is None
    assert audits(db) == []


def test_empty_information_not_saved(service, db):
    result = process(service, "안녕하세요.")

    assert result["status"] == "not_saved"
    assert result["persistence"]["decisions"] == []
    assert audits(db) == []


# 3. Save permission

def test_automatic_save_disabled(service, db):
    result = process(
        service,
        "세후 월급은 300만원입니다.",
        allow_save=False,
    )

    assert result["status"] == "not_saved"
    assert result["reason"] == "automatic_save_disabled"
    assert result["persistence"]["decisions"]
    assert read_row(db) is None
    assert audits(db) == []


# 4. Snapshot integrity

def test_single_snapshot_read(service, db, monkeypatch):
    reader = Mock(
        wraps=service.profile_db.get_profile_save_snapshot
    )

    monkeypatch.setattr(
        service.profile_db,
        "get_profile_save_snapshot",
        reader,
    )

    result = process(
        service,
        "세후 월급은 300만원입니다.",
    )

    assert result["status"] == "saved"
    reader.assert_called_once_with([INCOME])


def test_no_snapshot_read_for_age(service, monkeypatch):
    reader = Mock(
        wraps=service.profile_db.get_profile_save_snapshot
    )

    monkeypatch.setattr(
        service.profile_db,
        "get_profile_save_snapshot",
        reader,
    )

    result = process(service, "저는 26살입니다.")

    assert result["status"] == "not_saved"
    reader.assert_not_called()


# 5. Failure handling

def test_database_read_failure(service, db, monkeypatch):
    reader = Mock(
        side_effect=RuntimeError("Database unavailable")
    )

    monkeypatch.setattr(
        service.profile_db,
        "get_profile_save_snapshot",
        reader,
    )

    result = process(
        service,
        "세후 월급은 300만원입니다.",
    )

    assert result["status"] == "failed"
    assert result["reason"] == "profile_read_failed"
    assert read_row(db) is None
    assert audits(db) == []


def test_database_save_failure(service, db, monkeypatch):
    writer = Mock(
        side_effect=RuntimeError("Database unavailable")
    )

    monkeypatch.setattr(
        service.approval_service,
        "save_validated_profile_fields",
        writer,
    )

    result = process(
        service,
        "세후 월급은 300만원입니다.",
    )

    assert result["status"] == "failed"
    assert result["reason"] == "profile_save_failed"
    assert result["save_result"] is None
    assert read_row(db) is None
    assert audits(db) == []


def test_classification_failure_not_saved(service, db):
    classifier = Mock(
        side_effect=RuntimeError("Classification unavailable")
    )

    result = process(
        service,
        "세후 월급은 300만원입니다.",
        classifier=classifier,
    )

    assert result["status"] == "not_saved"
    assert read_row(db) is None
    assert audits(db) == []

