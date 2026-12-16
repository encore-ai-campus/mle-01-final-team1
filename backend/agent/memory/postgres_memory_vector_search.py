import math

import psycopg
from psycopg.rows import dict_row

from .memory_embedding import (
    MemoryEmbeddingService,
    EMBEDDING_MODEL,
    DIMENSIONS,
    validate_embedding,
)


def search_vector_memories(
    connection_config,
    request,
    user_id,
    *,
    embedding_service=None,
):
    """Retrieve automatic consultation memories by cosine similarity."""

    from .postgres_memory_search import (
        _result,
        _build_filters,
        _serialize_memory,
    )

    mode = request["search_mode"]

    # 1. Generate the query embedding.
    try:
        if embedding_service is None:
            embedding_service = MemoryEmbeddingService()

        generated = embedding_service.embed(
            request["query"]
        )

        if generated.get("status") != "completed":
            return _result(
                "failed", mode,
                reason="query_embedding_failed",
            )

        if (
            generated.get("model") != EMBEDDING_MODEL
            or generated.get("dimensions") != DIMENSIONS
        ):
            return _result(
                "failed", mode,
                reason="invalid_query_embedding_model",
            )

        vector = validate_embedding(
            generated["embedding"]
        )

        vector_text = "[" + ",".join(
            str(value) for value in vector
        ) + "]"

    except Exception:
        return _result(
            "failed", mode,
            reason="query_embedding_failed",
        )

    # 2. Apply ownership and metadata filters.
    conditions, params = _build_filters(
        request, user_id
    )

    conditions.extend([
        "embedding IS NOT NULL",
        "metadata->>'embedding_model' = %s",
        "metadata->>'embedding_dimensions' = %s",
        "extensions.vector_dims(embedding) = %s",
        "extensions.vector_norm(embedding) > 0",
    ])

    params.extend([
        EMBEDDING_MODEL,
        str(DIMENSIONS),
        DIMENSIONS,
    ])

    where_clause = " AND ".join(conditions)

    # 3. Calculate cosine similarity.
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
               metadata->>'event_at' AS event_at,
               1 - (
                   embedding
                   OPERATOR(extensions.<=>)
                   %s::extensions.vector
               ) AS similarity_score
        FROM public.memories
        WHERE {where_clause}
        ORDER BY
            similarity_score DESC,
            (metadata->>'event_at')::timestamptz DESC,
            created_at DESC,
            memory_id ASC
        LIMIT %s
    """

    query_params = [
        vector_text,
        *params,
        request["limit"],
    ]

    # 4. Execute the search.
    try:
        with psycopg.connect(**connection_config) as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SET LOCAL statement_timeout = '5000ms'"
                )

                cur.execute(sql, query_params)
                rows = cur.fetchall()

        memories = []

        for row in rows:
            score = float(row["similarity_score"])

            if not math.isfinite(score):
                raise ValueError("Invalid similarity score")

            if not -1.000001 <= score <= 1.000001:
                raise ValueError("Similarity score out of range")

            memory = _serialize_memory(row)

            memory["similarity_score"] = max(
                -1.0, min(1.0, score)
            )

            memories.append(memory)

        return _result(
            "found" if memories else "no_match",
            mode,
            memories,
        )

    except (
        psycopg.Error,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
    ):
        return _result(
            "failed", mode,
            reason="vector_search_failed",
        )
