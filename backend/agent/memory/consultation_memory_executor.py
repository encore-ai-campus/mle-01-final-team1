from datetime import datetime, timezone

from agent.memory.consultation_record_adapter import (
    build_record_from_memory_candidates,
)
from agent.profile.result_validation import (
    validate_record_memory_result,
)


def _result(status, recording=None, embedding=None):
    return {
        "status": status,
        "recording": recording,
        "embedding": embedding,
    }


def execute_consultation_memory(
    agent,
    result,
    response,
    *,
    event_at,
):
    """Execute memory persistence independently of the response."""

    # 1. Validate event timestamp and build the request.
    try:
        if (
            not isinstance(event_at, datetime)
            or event_at.utcoffset() is None
        ):
            raise ValueError("Timezone-aware event_at required")

        data = build_record_from_memory_candidates(
            result,
            response,
        )

    except Exception:
        return _result("failed")

    if data is None:
        return _result("skipped")

    # 2. Persist text memories.
    try:
        recording = agent.record_memory(
            data["request"],
            response=data["response"],
            consultation_kind=data["consultation_kind"],
            consultation_purpose=data["consultation_purpose"],
            is_hypothetical=data["is_hypothetical"],
            event_at=event_at.astimezone(timezone.utc),
        )

        validate_record_memory_result(recording)

    except Exception:
        return _result("failed")

    status = recording["status"]

    if status in {
        "failed",
        "skipped",
        "access_denied",
    }:
        return _result(
            status,
            recording=recording,
        )

    # 3. Process embeddings only for persisted memories.
    try:
        embedding = agent.process_embeddings(
            recording
        )

        if not isinstance(embedding, dict):
            raise ValueError("Invalid embedding result")

        embedding_status = embedding.get("status")

        if embedding_status not in {
            "completed",
            "partial",
            "skipped",
            "failed",
            "access_denied",
        }:
            raise ValueError("Invalid embedding status")

    except Exception:
        embedding = {
            "status": "failed",
            "results": [],
        }

    # 4. Preserve successful text persistence even if
    # embedding generation fails.
    if embedding["status"] == "access_denied":
        return _result("access_denied")

    if (
        status == "partial"
        or embedding["status"] != "completed"
    ):
        return _result(
            "partial",
            recording=recording,
            embedding=embedding,
        )

    return _result(
        status,
        recording=recording,
        embedding=embedding,
    )
