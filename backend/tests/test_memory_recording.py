from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from agent.memory.memory_recording import (
    record_consultation_memory,
    collect_embedding_targets,
    process_memory_embeddings,
)


OWNER = str(uuid4())
MEMORY_ID = str(uuid4())
NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def request():
    return {
        "operation": "record_memory",
        "event_id": "event_01",
        "consultation_id": "consultation_01",
        "turn_id": "turn_01",
        "event_type": "consultation_completed",
        "response_status": "completed",
        "final_advice": {
            "advice_id": "advice_01",
            "validation": "passed",
            "summary": "목돈 마련 상담 결과",
        },
    }


def response():
    return {
        "advice_id": "advice_01",
        "answer": "적금 상담 결과입니다.",
        "summary": "목돈 마련 상담 결과",
        "candidate_cards": [],
        "warnings": [],
    }


def receipt(status="inserted", memory_id=MEMORY_ID):
    result = {
        "memory_type": "consultation_summary",
        "status": status,
    }

    if memory_id is not None:
        result["memory_id"] = memory_id

    return result


def saved_result():
    return {
        "status": "saved",
        "saved_memories": [receipt()],
    }


@pytest.fixture
def service():
    service = MagicMock()

    service.save_memory_records.return_value = saved_result()

    service.ensure_memory_embedding.return_value = {
        "status": "saved",
    }

    return service


def record(service, **kwargs):
    return record_consultation_memory(
        service,
        request(),
        **{
            "authenticated_user_id": OWNER,
            "response": response(),
            "consultation_kind": "financial_planning",
            "consultation_purpose": "목돈 마련",
            "is_hypothetical": False,
            "event_at": NOW,
            **kwargs,
        }
    )


def test_save_memory(service):
    result = record(service)

    assert result["status"] == "saved"

    service.save_memory_records.assert_called_once()

    args = service.save_memory_records.call_args

    assert args.args[0][0]["memory_type"] == (
        "consultation_summary"
    )

    assert args.kwargs["authenticated_user_id"] == OWNER
    assert args.kwargs["event_at"] == NOW


def test_record_does_not_embed(service):
    record(service)

    service.ensure_memory_embedding.assert_not_called()


def test_hypothetical_skipped(service):
    result = record(
        service,
        is_hypothetical=True,
    )

    assert result["status"] == "skipped"

    service.save_memory_records.assert_not_called()


def test_general_consultation_skipped(service):
    result = record(
        service,
        consultation_kind="general",
    )

    assert result["status"] == "skipped"

    service.save_memory_records.assert_not_called()


@pytest.mark.parametrize("owner", [
    None,
    "",
    "invalid",
])
def test_invalid_owner(service, owner):
    result = record(
        service,
        authenticated_user_id=owner,
    )

    assert result["status"] == "access_denied"

    service.save_memory_records.assert_not_called()


def test_save_failure(service):
    service.save_memory_records.side_effect = RuntimeError()

    result = record(service)

    assert result["status"] == "failed"


def test_invalid_save_result(service):
    service.save_memory_records.return_value = {
        "status": "unknown",
        "saved_memories": [],
    }

    result = record(service)

    assert result["status"] == "failed"


def test_skipped_receipt_normalization(service):
    service.save_memory_records.return_value = {
        "status": "skipped",
        "saved_memories": [receipt("skipped")],
    }

    result = record(service)

    assert result["status"] == "skipped"
    assert "memory_id" not in result["saved_memories"][0]


@pytest.mark.parametrize("status", [
    "inserted",
    "updated",
    "duplicate",
])
def test_embedding_targets(status):
    result = {
        "status": (
            "duplicate" if status == "duplicate"
            else "saved"
        ),
        "saved_memories": [receipt(status)],
    }

    assert collect_embedding_targets(result) == [
        MEMORY_ID
    ]


@pytest.mark.parametrize("status", [
    "skipped",
    "failed",
])
def test_unsaved_memory_excluded(status):
    result = {
        "status": status,
        "saved_memories": [
            receipt(status, memory_id=None)
        ],
    }

    assert collect_embedding_targets(result) == []


def test_process_embedding(service):
    result = process_memory_embeddings(
        service,
        saved_result(),
        authenticated_user_id=OWNER,
    )

    assert result["status"] == "completed"

    service.ensure_memory_embedding.assert_called_once_with(
        MEMORY_ID,
        authenticated_user_id=OWNER,
        embedding_service=None,
    )


def test_embedding_service_forwarded(service):
    embedding = MagicMock()

    process_memory_embeddings(
        service,
        saved_result(),
        authenticated_user_id=OWNER,
        embedding_service=embedding,
    )

    args = service.ensure_memory_embedding.call_args

    assert args.kwargs["embedding_service"] is embedding


def test_existing_embedding(service):
    service.ensure_memory_embedding.return_value = {
        "status": "unchanged",
    }

    result = process_memory_embeddings(
        service,
        saved_result(),
        authenticated_user_id=OWNER,
    )

    assert result["status"] == "completed"
    assert result["results"][0]["status"] == "unchanged"


def test_embedding_failure(service):
    service.ensure_memory_embedding.return_value = {
        "status": "failed",
    }

    result = process_memory_embeddings(
        service,
        saved_result(),
        authenticated_user_id=OWNER,
    )

    assert result["status"] == "failed"

    service.save_memory_records.assert_not_called()


def test_embedding_exception(service):
    service.ensure_memory_embedding.side_effect = (
        RuntimeError()
    )

    result = process_memory_embeddings(
        service,
        saved_result(),
        authenticated_user_id=OWNER,
    )

    assert result["status"] == "failed"


def test_no_embedding_targets(service):
    result = process_memory_embeddings(
        service,
        {
            "status": "skipped",
            "saved_memories": [],
        },
        authenticated_user_id=OWNER,
    )

    assert result["status"] == "skipped"

    service.ensure_memory_embedding.assert_not_called()


def test_embedding_invalid_owner(service):
    result = process_memory_embeddings(
        service,
        saved_result(),
        authenticated_user_id="invalid",
    )

    assert result["status"] == "access_denied"

    service.ensure_memory_embedding.assert_not_called()


def test_partial_embedding_failure(service):
    second_id = str(uuid4())

    records = {
        "status": "saved",
        "saved_memories": [
            receipt(),
            {
                "memory_type": "recommendation",
                "status": "inserted",
                "memory_id": second_id,
            },
        ],
    }

    service.ensure_memory_embedding.side_effect = [
        {"status": "saved"},
        {"status": "failed"},
    ]

    result = process_memory_embeddings(
        service,
        records,
        authenticated_user_id=OWNER,
    )

    assert result["status"] == "partial"
    assert len(result["results"]) == 2


def test_stale_embedding_skipped(service):
    service.ensure_memory_embedding.return_value = {
        "status": "skipped",
    }

    result = process_memory_embeddings(
        service,
        saved_result(),
        authenticated_user_id=OWNER,
    )

    assert result["status"] == "skipped"


from agent.memory.memory_recording import (
    normalize_record_result,
)


def decision_request(action="accepted"):
    return {
        "operation": "record_memory",
        "event_id": "event_02",
        "consultation_id": "consultation_01",
        "turn_id": "turn_02",
        "event_type": "user_decision",
        "user_decision": {
            "decision": action,
            "target_ref": "product_01",
            "reason": "가입 조건 확인",
        },
    }


def verified_target():
    return {
        "candidate_id": "product_01",
        "name": "테스트 적금",
        "source_ref": "advice_01",
    }


def record_decision(service, action="accepted", **kwargs):
    service.save_memory_records.return_value = {
        "status": "saved",
        "saved_memories": [{
            "memory_type": "user_decision",
            "status": "inserted",
            "memory_id": MEMORY_ID,
        }],
    }

    return record_consultation_memory(
        service,
        decision_request(action),
        **{
            "authenticated_user_id": OWNER,
            "consultation_kind": "recommendation",
            "consultation_purpose": "적금 상담",
            "is_hypothetical": False,
            "event_at": NOW,
            "has_explicit_decision": True,
            "verified_target": verified_target(),
            **kwargs,
        }
    )


@pytest.mark.parametrize("action", [
    "accepted",
    "rejected",
    "deferred",
    "enrolled",
])
def test_record_user_decision(service, action):
    result = record_decision(service, action)

    assert result["status"] == "saved"

    service.save_memory_records.assert_called_once()

    records = service.save_memory_records.call_args.args[0]

    assert records[0]["memory_type"] == "user_decision"
    assert records[0]["metadata"]["decision"] == action

    service.ensure_memory_embedding.assert_not_called()


def test_unconfirmed_decision_skipped(service):
    result = record_decision(
        service,
        has_explicit_decision=False,
    )

    assert result["status"] == "skipped"
    service.save_memory_records.assert_not_called()


def test_hypothetical_decision_skipped(service):
    result = record_decision(
        service,
        is_hypothetical=True,
    )

    assert result["status"] == "skipped"
    service.save_memory_records.assert_not_called()


def test_unverified_target_rejected(service):
    result = record_decision(
        service,
        verified_target=None,
    )

    assert result["status"] == "failed"
    service.save_memory_records.assert_not_called()


def test_decision_target_mismatch(service):
    target = verified_target()
    target["candidate_id"] = "other_product"

    result = record_decision(
        service,
        verified_target=target,
    )

    assert result["status"] == "failed"
    service.save_memory_records.assert_not_called()


def test_decision_owner_invalid(service):
    result = record_decision(
        service,
        authenticated_user_id="invalid",
    )

    assert result["status"] == "access_denied"
    service.save_memory_records.assert_not_called()


def test_inserted_and_skipped_normalization():
    result = normalize_record_result({
        "status": "partial",
        "saved_memories": [
            receipt("inserted"),
            {
                "memory_type": "recommendation",
                "status": "skipped",
            },
        ],
    })

    assert result["status"] == "saved"


def test_duplicate_and_skipped_normalization():
    result = normalize_record_result({
        "status": "partial",
        "saved_memories": [
            receipt("duplicate"),
            {
                "memory_type": "recommendation",
                "status": "skipped",
            },
        ],
    })

    assert result["status"] == "duplicate"


def test_actual_partial_failure_preserved():
    result = normalize_record_result({
        "status": "partial",
        "saved_memories": [
            receipt("inserted"),
            {
                "memory_type": "recommendation",
                "status": "failed",
            },
        ],
    })

    assert result["status"] == "partial"


def test_access_denied_receipts_hidden():
    result = normalize_record_result({
        "status": "access_denied",
        "saved_memories": [receipt()],
    })

    assert result["status"] == "access_denied"
    assert result["saved_memories"] == []


def test_invalid_writer_status_rejected():
    with pytest.raises(ValueError):
        normalize_record_result({
            "status": "unknown",
            "saved_memories": [],
        })
