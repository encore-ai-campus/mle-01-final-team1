from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .memory_record_policy import MEMORY_ORIGIN
from .memory_record_validation import validate_memory_owner
from .memory_search_validation import (
    validate_memory_search_request,
)


def _result(status, mode, retrieved=None, reason=None):
    result = {
        "retrieval_status": status,
        "retrieved": retrieved or [],
        "search_mode": mode,
    }

    if reason:
        result["reason"] = reason

    return result


def _build_filters(request, user_id):
    conditions = [
        "user_id = %s",
        "metadata->>'origin' = %s",
        "memory_type = ANY(%s)",
        "consultation_id IS NOT NULL",
        "event_id IS NOT NULL",
        "metadata->>'event_at' IS NOT NULL",
    ]

    params = [
        user_id,
        MEMORY_ORIGIN,
        request["memory_types"],
    ]

    for field in ("consultation_id", "event_id"):
        if field in request:
            conditions.append(f"{field} = %s")
            params.append(request[field])

    if "recommendation_category" in request:
        conditions.append(
            "metadata->'recommendations' @> %s::jsonb"
        )

        from psycopg.types.json import Jsonb

        params.append(Jsonb([{
            "category": request["recommendation_category"],
            "agent": (
                "policy"
                if request["recommendation_category"] == "youth_policy"
                else "product"
            ),
        }]))

    if "decision" in request:
        conditions.append(
            "metadata->>'decision' = %s"
        )
        params.append(request["decision"])

    return conditions, params


def _serialize_memory(row):
    return {
        "memory_id": str(row["memory_id"]),
        "memory_type": row["memory_type"],
        "consultation_id": row["consultation_id"],
        "event_id": row["event_id"],
        "content": row["content"],
        "source_ref": row["source_ref"],
        "target_ref": row["target_ref"],
        "metadata": row["metadata"],
        "created_at": row["created_at"].isoformat(),
        "event_at": row["event_at"],
    }


def search_consultation_memories(
    connection_config,
    request,
    *,
    authenticated_user_id,
    embedding_service=None,
):
    mode = "metadata"

    if not validate_memory_owner(authenticated_user_id):
        return _result("access_denied", mode)

    try:
        request = validate_memory_search_request(request)
        mode = request["search_mode"]
    except (ValueError, TypeError):
        return _result(
            "failed", mode,
            reason="invalid_search_request",
        )

    user_id = str(UUID(authenticated_user_id))

    if mode in {"semantic", "hybrid"}:
        from .postgres_memory_vector_search import (
            search_vector_memories,
        )

        return search_vector_memories(
            connection_config,
            request,
            user_id,
            embedding_service=embedding_service,
        )

    conditions, params = _build_filters(
        request, user_id
    )

    if mode == "keyword":
        conditions.append(
            "POSITION(LOWER(%s) IN LOWER(content)) > 0"
        )
        params.append(request["query"])

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT memory_id,
               memory_type,
               consultation_id,
               event_id,
               content,
               source_ref,
               target_ref,
               metadata,
               created_at,
               metadata->>'event_at' AS event_at
        FROM public.memories
        WHERE {where_clause}
        ORDER BY
            (metadata->>'event_at')::timestamptz DESC,
            created_at DESC,
            memory_id ASC
        LIMIT %s
    """

    params.append(request["limit"])

    try:
        with psycopg.connect(**connection_config) as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SET LOCAL statement_timeout = '5000ms'"
                )

                cur.execute(sql, params)
                rows = cur.fetchall()

        memories = [
            _serialize_memory(row)
            for row in rows
        ]

        return _result(
            "found" if memories else "no_match",
            mode,
            memories,
        )

    except (psycopg.Error, ValueError, TypeError):
        return _result(
            "failed", mode,
            reason="memory_search_failed",
        )
