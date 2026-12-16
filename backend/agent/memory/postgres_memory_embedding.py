from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from .memory_embedding import (
    EMBEDDING_MODEL,
    DIMENSIONS,
    validate_embedding,
    prepare_embedding_text,
)
from .memory_record_policy import MEMORY_ORIGIN
from .memory_record_validation import validate_memory_owner


def _result(status, reason=None):
    result = {"status": status}

    if reason:
        result["reason"] = reason

    return result


def ensure_memory_embedding(
    connection_config,
    memory_id,
    *,
    authenticated_user_id,
    embedding_service,
):
    """Generate and store an embedding for an owned memory."""

    if not validate_memory_owner(authenticated_user_id):
        return _result("access_denied")

    try:
        memory_id = str(UUID(memory_id))
        user_id = str(UUID(authenticated_user_id))
    except (ValueError, TypeError, AttributeError):
        return _result("failed", "invalid_id")

    # Phase 1: Read the committed memory.
    try:
        with psycopg.connect(**connection_config) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SET LOCAL statement_timeout = '5000ms'"
                )

                cur.execute(
                    """
                    SELECT event_id, content,
                           embedding IS NOT NULL,
                           metadata
                    FROM public.memories
                    WHERE memory_id = %s
                      AND user_id = %s
                      AND metadata->>'origin' = %s
                      AND memory_type IN (
                          'consultation_summary',
                          'recommendation',
                          'user_decision'
                      )
                    """,
                    (memory_id, user_id, MEMORY_ORIGIN),
                )

                row = cur.fetchone()

        if row is None:
            return _result("not_found")

        event_id, content, has_embedding, metadata = row

        if not event_id or not isinstance(metadata, dict):
            return _result("failed", "invalid_memory")

        if (
            has_embedding
            and metadata.get("embedding_model") == EMBEDDING_MODEL
            and metadata.get("embedding_dimensions") == DIMENSIONS
        ):
            return _result("unchanged")

    except psycopg.Error:
        return _result("failed", "memory_read_failed")

    # Phase 2: Generate outside the DB transaction.
    try:
        generated = embedding_service.embed(prepare_embedding_text(content))

        if generated.get("status") != "completed":
            return _result("failed", "embedding_generation_failed")

        if (
            generated.get("model") != EMBEDDING_MODEL
            or generated.get("dimensions") != DIMENSIONS
        ):
            return _result("failed", "invalid_embedding_model")

        vector = validate_embedding(generated["embedding"])

        vector_text = "[" + ",".join(
            str(value) for value in vector
        ) + "]"

    except Exception:
        return _result("failed", "embedding_generation_failed")

    # Phase 3: Store only if the memory has not changed.
    try:
        with psycopg.connect(**connection_config) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SET LOCAL lock_timeout = '3000ms'"
                )
                cur.execute(
                    "SET LOCAL statement_timeout = '5000ms'"
                )

                cur.execute(
                    """
                    UPDATE public.memories
                    SET embedding = %s::extensions.vector,
                        metadata = metadata || %s
                    WHERE memory_id = %s
                      AND user_id = %s
                      AND event_id = %s
                      AND content = %s
                      AND metadata->>'origin' = %s
                      AND (
                          embedding IS NULL
                          OR metadata->>'embedding_model'
                              IS DISTINCT FROM %s
                          OR metadata->>'embedding_dimensions'
                              IS DISTINCT FROM %s
                      )
                    """,
                    (
                        vector_text,
                        Jsonb({
                            "embedding_model": EMBEDDING_MODEL,
                            "embedding_dimensions": DIMENSIONS,
                        }),
                        memory_id,
                        user_id,
                        event_id,
                        content,
                        MEMORY_ORIGIN,
                        EMBEDDING_MODEL,
                        str(DIMENSIONS),
                    ),
                )

                updated = cur.rowcount

            conn.commit()

        if updated == 1:
            return _result("saved")

        return _result("skipped", "memory_changed_or_already_embedded")

    except psycopg.Error:
        return _result("failed", "embedding_write_failed")

