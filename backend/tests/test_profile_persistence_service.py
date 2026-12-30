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
AVAILABLE = "financial_profile.available_assets_krw"


def available_asset_statement(amount="500만 원"):
    return (
        f'현재 실제로 모아둔 사용 가능 자산은 {amount}이야. '
        '이 돈과 매달 저축할 수 있는 금액을 고려해서 1년 동안 저축할 수 있는 적금 상품을 추천해 줘.'
    )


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


def test_actual_available_assets_saved_from_fallback_candidate(service, db):
    question = available_asset_statement()
    quote = question.split('.')[0]

    def fallback(_request):
        return {'candidates': [{
            'field': AVAILABLE,
            'raw_value': 5_000_000,
            'quote': quote,
        }]}

    result = service.process(
        question,
        turn_id='integration-turn-1',
        classification_model=classify_all,
        fallback_model=fallback,
        as_of=AS_OF,
        allow_save=True,
    )

    assert result['status'] == 'saved'
    assert read_row(db)['available_assets_krw'] == 5_000_000
    assert result['save_result']['fields'][0]['field'] == AVAILABLE
    assert result['save_result']['source_refs'][AVAILABLE].startswith('auto_profile_')


def test_same_available_assets_are_unchanged_without_second_write(service, db):
    question = available_asset_statement()

    first = process(service, question)
    second = process(service, question)

    assert first['status'] == 'saved'
    assert second['status'] == 'unchanged'
    assert read_row(db)['available_assets_krw'] == 5_000_000
    assert len(audits(db)) == 1


def test_changed_available_assets_follow_existing_update_policy(service, db):
    seed(db, version=2, available_assets_krw=5_000_000)

    result = process(service, available_asset_statement('600만 원'))

    assert result['status'] == 'saved'
    assert result['save_result']['fields'][0]['status'] == 'updated'
    assert read_row(db)['available_assets_krw'] == 6_000_000


@pytest.mark.parametrize('subject, context, assertion', [
    ('other', 'actual', 'statement'),
    ('self', 'hypothetical', 'statement'),
    ('self', 'consultation', 'statement'),
])
def test_non_actual_available_assets_are_not_saved(service, db, subject, context, assertion):
    result = process(
        service,
        available_asset_statement(),
        classifier=classify_context(subject, context, assertion),
    )

    assert result['status'] == 'not_saved'
    assert read_row(db) is None
    assert audits(db) == []


def test_zero_available_assets_are_saved_as_zero_not_missing(service, db):
    result = process(service, available_asset_statement('0원'))

    assert result['status'] == 'saved'
    assert read_row(db)['available_assets_krw'] == 0


def test_available_and_total_assets_are_saved_to_distinct_fields(service, db):
    question = '사용 가능 자산은 500만 원이고 총자산은 1,000만 원이야.'

    result = process(service, question)

    assert result['status'] == 'saved'
    row = read_row(db)
    assert row['available_assets_krw'] == 5_000_000
    assert row['total_assets_krw'] == 10_000_000


def test_prepare_context_returns_saved_available_assets(service, db):
    from agent.profile.context_service import run_prepare_context

    result = run_prepare_context(
        {
            'operation': 'prepare_context',
            'consultation_purpose': '저축 상담',
            'information_requests': [{
                'field': AVAILABLE,
                'scope': {'scope_type': 'global'},
                'requirement': 'optional',
            }],
            'memory_policy': 'none',
        },
        user_text=available_asset_statement(),
        turn_id='integration-turn-1',
        consultation_id='consultation-1',
        authenticated_user_id=service.user_id,
        persistence_service=service,
        classification_model=classify_all,
        memory_service=Mock(),
        as_of=AS_OF,
        allow_profile_save=True,
    )

    row = next(item for item in result['resolved_information'] if item['field'] == AVAILABLE)
    assert row['value'] == 5_000_000
    assert result['profile_updates'][0]['field'] == AVAILABLE
    assert read_row(db)['available_assets_krw'] == 5_000_000


def test_total_assets_ui_phrase_saves_without_overwriting_available_assets(service, db):
    seed(db, version=1, available_assets_krw=5_000_000)
    question = (
        '\ud604\uc7ac \ub0b4 \uc804\uccb4 \ubcf4\uc720 \uc790\uc0b0\uc740 1,000\ub9cc \uc6d0\uc774\uc57c. '
        '\uae30\uc874 \uc6d4 \uc800\ucd95 \uac00\ub2a5\uc561\uc744 \uae30\uc900\uc73c\ub85c '
        '1\ub144 \ub9cc\uae30 \uc801\uae08 \uc0c1\ud488\uc744 \ucd94\ucc9c\ud574 \uc918.'
    )

    result = process(service, question)

    assert result['status'] == 'saved'
    row = read_row(db)
    assert row['total_assets_krw'] == 10_000_000
    assert row['available_assets_krw'] == 5_000_000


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

def _prepare_saving_context(service, **kwargs):
    from agent.profile.context_service import run_prepare_context

    return run_prepare_context(
        {
            "operation": "prepare_context",
            "consultation_purpose": "저축 상담",
            "information_requests": [{
                "field": INCOME,
                "scope": {"scope_type": "global"},
                "requirement": "required",
            }],
            "memory_policy": "none",
        },
        user_text="세후 월급은 300만원입니다.",
        turn_id="integration-turn-1",
        consultation_id="consultation-1",
        authenticated_user_id=service.user_id,
        persistence_service=service,
        classification_model=classify_all,
        memory_service=Mock(),
        as_of=AS_OF,
        allow_profile_save=True,
        **kwargs,
    )


def test_context_conflict_is_rejected_before_profile_write(service, db):
    seed(db, version=2, monthly_net_income_krw=2500000)
    answer = {
        "field": INCOME,
        "scope": {"scope_type": "global"},
        "status": "available",
        "value": 2800000,
        "source": "user_input",
        "source_ref": "question-1",
    }
    with pytest.raises(ValueError, match="Conflict with validated user answer"):
        _prepare_saving_context(service, answer_observations=[answer])
    assert read_row(db)["monthly_net_income_krw"] == 2500000
    assert read_row(db)["version"] == 2
    assert audits(db) == []


def test_committed_receipt_survives_later_context_failure(service, db, monkeypatch):
    from agent.profile import context_service

    receipts = []
    monkeypatch.setattr(context_service, "prepare_context", Mock(side_effect=RuntimeError("context failed")))
    with pytest.raises(RuntimeError, match="context failed"):
        _prepare_saving_context(service, on_profile_saved=receipts.extend)
    assert read_row(db)["monthly_net_income_krw"] == 3000000
    assert len(audits(db)) == 1
    assert len(receipts) == 1
    assert receipts[0]["field"] == INCOME
    assert receipts[0]["source_ref"].startswith("auto_profile_")
