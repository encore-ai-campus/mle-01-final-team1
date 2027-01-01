from datetime import timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.memory.memory_embedding import (
    EMBEDDING_MODEL,
    DIMENSIONS,
)

from test_postgres_memory_writer_integration import (
    db as db_fixture,
    ensure_test_user,
    owner as owner_fixture,
    record,
    save,
    NOW,
)


# Re-export fixtures for pytest discovery without unused-import shadowing.
db = db_fixture
owner = owner_fixture

pytestmark = pytest.mark.postgres


def vector(x=1.0, y=0.0):
    return [x, y] + [0.0] * (DIMENSIONS - 2)


@pytest.fixture
def embedding():
    service = MagicMock()

    service.embed.return_value = {
        "status": "completed",
        "model": EMBEDDING_MODEL,
        "dimensions": DIMENSIONS,
        "embedding": vector(),
    }

    return service


def store(
    db,
    owner,
    event_id="event_01",
    content="Savings consultation",
    memory_type="recommendation",
    consultation_id="consultation_01",
    values=None,
    model=EMBEDDING_MODEL,
    at=NOW,
):
    service, conn = db

    item = record(
        memory_type=memory_type,
        event_id=event_id,
        content=content,
    )

    item["consultation_id"] = consultation_id

    result = save(db, owner, [item], at)

    assert result["status"] == "saved"

    memory_id = result["saved_memories"][0]["memory_id"]

    if values is not None:
        vector_text = "[" + ",".join(
            str(value) for value in values
        ) + "]"

        conn.execute(
            """
            UPDATE public.memories
            SET embedding = %s::extensions.vector,
                metadata = metadata || jsonb_build_object(
                    'embedding_model', %s::text,
                    'embedding_dimensions', %s::integer
                )
            WHERE memory_id = %s
              AND user_id = %s
            """,
            (
                vector_text,
                model,
                DIMENSIONS,
                memory_id,
                owner,
            ),
        )

    return memory_id


def search(db, owner, embedding, **kwargs):
    service, _ = db

    request = {
        "purpose": "Previous savings consultation",
        "search_mode": "semantic",
        "query": "Savings plan",
        **kwargs,
    }

    return service.search_consultation_memories(
        request,
        authenticated_user_id=owner,
        embedding_service=embedding,
    )


def test_cosine_similarity_order(db, owner, embedding):
    store(
        db, owner,
        event_id="same",
        values=vector(1.0, 0.0),
    )

    store(
        db, owner,
        event_id="similar",
        values=vector(0.8, 0.6),
    )

    store(
        db, owner,
        event_id="orthogonal",
        values=vector(0.0, 1.0),
    )

    store(
        db, owner,
        event_id="opposite",
        values=vector(-1.0, 0.0),
    )

    result = search(db, owner, embedding)

    assert result["retrieval_status"] == "found"

    items = result["retrieved"]

    assert [item["event_id"] for item in items] == [
        "same",
        "similar",
        "orthogonal",
        "opposite",
    ]

    assert [
        item["similarity_score"] for item in items
    ] == pytest.approx([1.0, 0.8, 0.0, -1.0])

    embedding.embed.assert_called_once()


def test_user_isolation(db, owner, embedding):
    other_owner = str(uuid4())
    ensure_test_user(db, other_owner)

    store(db, owner, values=vector())

    store(
        db, other_owner,
        content="Another user's memory",
        values=vector(),
    )

    result = search(db, owner, embedding)

    assert result["retrieval_status"] == "found"
    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["content"] == (
        "Savings consultation"
    )


def test_memory_type_filter(db, owner, embedding):
    store(
        db, owner,
        memory_type="recommendation",
        values=vector(),
    )

    store(
        db, owner,
        memory_type="consultation_summary",
        values=vector(),
    )

    result = search(
        db, owner, embedding,
        memory_types=["recommendation"],
    )

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["memory_type"] == (
        "recommendation"
    )


def test_consultation_filter(db, owner, embedding):
    store(
        db, owner,
        consultation_id="consultation_01",
        values=vector(),
    )

    store(
        db, owner,
        consultation_id="consultation_02",
        values=vector(),
    )

    result = search(
        db, owner, embedding,
        consultation_id="consultation_02",
    )

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["consultation_id"] == (
        "consultation_02"
    )


def test_event_filter(db, owner, embedding):
    store(
        db, owner,
        event_id="event_01",
        values=vector(),
    )

    store(
        db, owner,
        event_id="event_02",
        values=vector(),
    )

    result = search(
        db, owner, embedding,
        event_id="event_02",
    )

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["event_id"] == "event_02"


def test_missing_embedding_excluded(db, owner, embedding):
    store(db, owner, event_id="without_vector")

    store(
        db, owner,
        event_id="with_vector",
        values=vector(),
    )

    result = search(db, owner, embedding)

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["event_id"] == (
        "with_vector"
    )


def test_wrong_model_excluded(db, owner, embedding):
    store(
        db, owner,
        event_id="old_model",
        values=vector(),
        model="old-model",
    )

    store(
        db, owner,
        event_id="current_model",
        values=vector(),
    )

    result = search(db, owner, embedding)

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["event_id"] == (
        "current_model"
    )


def test_zero_vector_excluded(db, owner, embedding):
    store(
        db, owner,
        event_id="zero",
        values=vector(0.0, 0.0),
    )

    store(
        db, owner,
        event_id="valid",
        values=vector(),
    )

    result = search(db, owner, embedding)

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["event_id"] == "valid"


def test_legacy_origin_excluded(db, owner, embedding):
    _, conn = db

    memory_id = store(
        db, owner,
        event_id="legacy",
        values=vector(),
    )

    conn.execute(
        """
        UPDATE public.memories
        SET metadata = metadata || jsonb_build_object(
            'origin', 'finpath_consultation_saved_v1'
        )
        WHERE memory_id = %s
          AND user_id = %s
        """,
        (memory_id, owner),
    )

    store(
        db, owner,
        event_id="automatic",
        values=vector(),
    )

    result = search(db, owner, embedding)

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["event_id"] == "automatic"


def test_top_k(db, owner, embedding):
    for index, values in enumerate([
        vector(1.0, 0.0),
        vector(0.8, 0.6),
        vector(0.0, 1.0),
    ]):
        store(
            db, owner,
            event_id=f"event_{index}",
            values=values,
        )

    result = search(
        db, owner, embedding,
        limit=2,
    )

    assert [
        item["event_id"]
        for item in result["retrieved"]
    ] == ["event_0", "event_1"]


def test_similarity_tie_latest_first(db, owner, embedding):
    store(
        db, owner,
        event_id="old",
        values=vector(),
        at=NOW,
    )

    store(
        db, owner,
        event_id="new",
        values=vector(),
        at=NOW + timedelta(seconds=1),
    )

    result = search(db, owner, embedding)

    assert [
        item["event_id"]
        for item in result["retrieved"]
    ] == ["new", "old"]


def test_hybrid_search(db, owner, embedding):
    store(
        db, owner,
        memory_type="recommendation",
        values=vector(),
    )

    store(
        db, owner,
        memory_type="consultation_summary",
        values=vector(),
    )

    result = search(
        db, owner, embedding,
        search_mode="hybrid",
        memory_types=["recommendation"],
    )

    assert result["retrieval_status"] == "found"
    assert result["search_mode"] == "hybrid"
    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["memory_type"] == (
        "recommendation"
    )


def test_no_match(db, owner, embedding):
    result = search(db, owner, embedding)

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved"] == []


def test_updated_summary_excluded_until_reembedded(
    db, owner, embedding
):
    store(
        db, owner,
        memory_type="consultation_summary",
        values=vector(),
    )

    updated = save(
        db, owner,
        [
            record(
                event_id="event_02",
                content="Updated consultation",
            )
        ],
        NOW + timedelta(seconds=1),
    )

    assert updated["status"] == "saved"

    result = search(db, owner, embedding)

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved"] == []
