import json
from uuid import UUID

from .memory_record_policy import MEMORY_ORIGIN


MEMORY_TYPES = frozenset({
    "consultation_summary",
    "recommendation",
    "user_decision",
})

REQUIRED_FIELDS = frozenset({
    "memory_type",
    "consultation_id",
    "event_id",
    "content",
    "source_ref",
    "metadata",
})

OPTIONAL_FIELDS = frozenset({
    "target_ref",
})


def validate_memory_owner(user_id):
    if not isinstance(user_id, str):
        return False

    try:
        UUID(user_id)
        return True
    except ValueError:
        return False


def _require_text(value, field, limit):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
    ):
        raise ValueError(f"Invalid {field}")


def validate_memory_record(record):
    if not isinstance(record, dict):
        raise ValueError("Invalid memory record")

    keys = set(record)

    if not REQUIRED_FIELDS <= keys:
        raise ValueError("Missing required fields")

    if keys - REQUIRED_FIELDS - OPTIONAL_FIELDS:
        raise ValueError("Unexpected memory fields")

    if record["memory_type"] not in MEMORY_TYPES:
        raise ValueError("Invalid memory type")

    for field in (
        "consultation_id",
        "event_id",
        "source_ref",
    ):
        _require_text(record[field], field, 200)

    _require_text(record["content"], "content", 32000)

    target_ref = record.get("target_ref")

    if target_ref is not None:
        _require_text(target_ref, "target_ref", 200)

    metadata = record["metadata"]

    if not isinstance(metadata, dict):
        raise ValueError("Invalid metadata")

    if metadata.get("origin") != MEMORY_ORIGIN:
        raise ValueError("Invalid memory origin")

    _require_text(
        metadata.get("turn_id"),
        "turn_id",
        200,
    )

    try:
        encoded = json.dumps(
            metadata,
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Invalid metadata JSON") from exc

    if len(encoded) > 128000:
        raise ValueError("Metadata too large")


def validate_memory_batch(records):
    if not isinstance(records, list):
        raise ValueError("Invalid memory batch")

    if len(records) > 3:
        raise ValueError("Too many memory records")

    if not records:
        return

    for record in records:
        validate_memory_record(record)

    for field in (
        "consultation_id",
        "event_id",
    ):
        if len({r[field] for r in records}) != 1:
            raise ValueError(f"Mixed {field}")

    if len({
        r["metadata"]["turn_id"]
        for r in records
    }) != 1:
        raise ValueError("Mixed turn_id")

    types = [r["memory_type"] for r in records]

    if len(types) != len(set(types)):
        raise ValueError("Duplicate memory type")
