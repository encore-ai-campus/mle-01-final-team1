from datetime import datetime, timezone
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from .memory_record_policy import MEMORY_ORIGIN
from .memory_record_validation import (
    validate_memory_owner,
    validate_memory_batch,
)
from services.account_lock import acquire_account_lock


def _result(status, memories=None):
    return {
        "status": status,
        "saved_memories": memories or [],
    }


def _receipt(record, status, memory_id=None, reason=None):
    result = {
        "memory_type": record["memory_type"],
        "status": status,
    }

    if memory_id is not None:
        result["memory_id"] = str(memory_id)

    if reason:
        result["reason"] = reason

    return result


def _event_timestamp(value):
    if not isinstance(value, datetime):
        raise ValueError("Invalid event timestamp")

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timezone required")

    return value.astimezone(timezone.utc).isoformat(
        timespec="microseconds"
    )


def _insert_record(cur, user_id, record, metadata):
    memory_id = str(uuid4())

    cur.execute(
        """
        INSERT INTO public.memories (
            memory_id, user_id, memory_type,
            consultation_id, event_id,
            content, source_ref, target_ref, metadata
        )
        SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s
        WHERE EXISTS (
            SELECT 1 FROM public.users WHERE id::text = %s
        )
        ON CONFLICT DO NOTHING
        RETURNING memory_id
        """,
        (
            memory_id,
            user_id,
            record["memory_type"],
            record["consultation_id"],
            record["event_id"],
            record["content"],
            record["source_ref"],
            record.get("target_ref"),
            Jsonb(metadata),
            user_id,
        ),
    )

    return cur.fetchone()


def _save_summary(cur, user_id, record, metadata):
    cur.execute(
        """
        SELECT memory_id, event_id, metadata
        FROM public.memories
        WHERE user_id = %s
          AND consultation_id = %s
          AND memory_type = 'consultation_summary'
        FOR UPDATE
        """,
        (user_id, record["consultation_id"]),
    )

    existing = cur.fetchone()

    if existing is None:
        inserted = _insert_record(
            cur, user_id, record, metadata
        )

        if inserted is None:
            raise ValueError("Summary insert conflict")

        return _receipt(record, "inserted", inserted[0])

    memory_id, previous_event_id, previous_metadata = existing

    if (
        not isinstance(previous_metadata, dict)
        or previous_metadata.get("origin") != MEMORY_ORIGIN
    ):
        raise ValueError("Unexpected memory origin")

    if previous_event_id == record["event_id"]:
        return _receipt(record, "duplicate", memory_id)

    previous_at = previous_metadata.get("event_at")

    if not isinstance(previous_at, str):
        return _receipt(
            record, "skipped", memory_id,
            "previous_event_order_unknown",
        )

    previous_time = datetime.fromisoformat(previous_at)
    current_time = datetime.fromisoformat(metadata["event_at"])

    if previous_time.utcoffset() is None:
        raise ValueError("Invalid previous timestamp")

    if current_time <= previous_time:
        return _receipt(
            record, "skipped", memory_id,
            "stale_event",
        )

    cur.execute(
        """
        UPDATE public.memories
        SET event_id = %s,
            content = %s,
            source_ref = %s,
            target_ref = %s,
            metadata = %s,
            embedding = NULL
        WHERE memory_id = %s
          AND user_id = %s
        """,
        (
            record["event_id"],
            record["content"],
            record["source_ref"],
            record.get("target_ref"),
            Jsonb(metadata),
            memory_id,
            user_id,
        ),
    )

    if cur.rowcount != 1:
        raise ValueError("Summary update failed")

    return _receipt(record, "updated", memory_id)


def _save_history(cur, user_id, record, metadata):
    inserted = _insert_record(
        cur, user_id, record, metadata
    )

    if inserted is not None:
        return _receipt(record, "inserted", inserted[0])

    cur.execute(
        """
        SELECT memory_id, metadata
        FROM public.memories
        WHERE user_id = %s
          AND consultation_id = %s
          AND event_id = %s
          AND memory_type = %s
        """,
        (
            user_id,
            record["consultation_id"],
            record["event_id"],
            record["memory_type"],
        ),
    )

    existing = cur.fetchone()

    if (
        existing is None
        or not isinstance(existing[1], dict)
        or existing[1].get("origin") != MEMORY_ORIGIN
    ):
        raise ValueError("Unexpected history conflict")

    return _receipt(record, "duplicate", existing[0])


def _aggregate(receipts):
    statuses = {item["status"] for item in receipts}

    if statuses == {"duplicate"}:
        return "duplicate"

    if statuses == {"skipped"}:
        return "skipped"

    if statuses <= {"inserted", "updated", "duplicate"}:
        return "saved"

    return "partial"


def save_memory_records(
    connection_config,
    records,
    *,
    authenticated_user_id,
    event_at,
):
    """Save an automatic memory event in one transaction."""

    if not validate_memory_owner(authenticated_user_id):
        return _result("access_denied")

    try:
        validate_memory_batch(records)
        timestamp = _event_timestamp(event_at)
    except (ValueError, TypeError):
        return _result("failed")

    if not records:
        return _result("skipped")

    user_id = str(UUID(authenticated_user_id))
    consultation_id = records[0]["consultation_id"]

    receipts = []

    try:
        with psycopg.connect(**connection_config) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SET LOCAL lock_timeout = '3000ms'"
                )
                cur.execute(
                    "SET LOCAL statement_timeout = '5000ms'"
                )

                acquire_account_lock(cur, user_id)

                # Serialize automatic writes for the same consultation.
                cur.execute(
                    """
                    SELECT pg_advisory_xact_lock(
                        hashtextextended(%s, 0)
                    )
                    """,
                    (
                        f"{MEMORY_ORIGIN}:{user_id}:{consultation_id}",
                    ),
                )

                for record in records:
                    metadata = {
                        **record["metadata"],
                        "event_at": timestamp,
                    }

                    if record["memory_type"] == "consultation_summary":
                        receipt = _save_summary(
                            cur, user_id, record, metadata
                        )
                    else:
                        receipt = _save_history(
                            cur, user_id, record, metadata
                        )

                    receipts.append(receipt)

            conn.commit()

        return _result(_aggregate(receipts), receipts)

    except (psycopg.Error, ValueError, TypeError):
        return _result(
            "failed",
            [
                _receipt(
                    record,
                    "failed",
                    reason="transaction_failed",
                )
                for record in records
            ],
        )
