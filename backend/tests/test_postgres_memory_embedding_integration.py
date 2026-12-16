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
    owner as owner_fixture,
    record,
    save,
    NOW,
    ORIGIN,
)


# Re-export fixtures for pytest discovery without unused-import shadowing.
db = db_fixture
owner = owner_fixture

pytestmark = pytest.mark.postgres


@pytest.fixture
def embedding():
    service = MagicMock()

    service.embed.return_value = {
        "status": "completed",
        "model": EMBEDDING_MODEL,
        "dimensions": DIMENSIONS,
        "embedding": [0.1] * DIMENSIONS,
    }

    return service


def create_memory(db, owner, **kwargs):
    result = save(db, owner, [record(**kwargs)])

    assert result["status"] == "saved"

    return result["saved_memories"][0]["memory_id"]


def ensure(db, owner, memory_id, embedding):
    service, _ = db

    return service.ensure_memory_embedding(
        memory_id,
        authenticated_user_id=owner,
        embedding_service=embedding,
    )


def read_memory(db, owner, memory_id):
    _, conn = db

    return conn.execute(
        """
        SELECT content,
               event_id,
               metadata,
               embedding IS NOT NULL,
               extensions.vector_dims(embedding),
               embedding::text
        FROM public.memories
        WHERE memory_id = %s
          AND user_id = %s
        """,
        (memory_id, owner),
    ).fetchone()


def test_real_vector_storage(db, owner, embedding):
    memory_id = create_memory(db, owner)

    result = ensure(db, owner, memory_id, embedding)

    assert result["status"] == "saved"

    stored = read_memory(db, owner, memory_id)

    assert stored[3] is True
    assert stored[4] == DIMENSIONS

    values = [
        float(value)
        for value in stored[5].strip("[]").split(",")
    ]

    assert len(values) == DIMENSIONS
    assert values == pytest.approx([0.1] * DIMENSIONS)


def test_embedding_metadata(db, owner, embedding):
    memory_id = create_memory(db, owner)

    assert ensure(
        db, owner, memory_id, embedding
    )["status"] == "saved"

    metadata = read_memory(db, owner, memory_id)[2]

    assert metadata["embedding_model"] == EMBEDDING_MODEL
    assert metadata["embedding_dimensions"] == DIMENSIONS
    assert metadata["origin"] == ORIGIN
    assert metadata["turn_id"] == "turn_event_01"
    assert "event_at" in metadata


def test_duplicate_embedding(db, owner, embedding):
    memory_id = create_memory(db, owner)

    first = ensure(db, owner, memory_id, embedding)
    second = ensure(db, owner, memory_id, embedding)

    assert first["status"] == "saved"
    assert second["status"] == "unchanged"
    assert embedding.embed.call_count == 1


def test_other_user_cannot_embed(db, owner, embedding):
    memory_id = create_memory(db, owner)

    result = ensure(
        db, str(uuid4()), memory_id, embedding
    )

    assert result["status"] == "not_found"
    embedding.embed.assert_not_called()

    assert read_memory(db, owner, memory_id)[3] is False


def test_legacy_memory_excluded(db, owner, embedding):
    _, conn = db

    memory_id = str(uuid4())

    conn.execute(
        """
        INSERT INTO public.memories (
            memory_id, user_id, memory_type,
            content, source_ref, metadata
        )
        VALUES (
            %s, %s, 'user_decision',
            'Existing saved plan', 'legacy_ref',
            '{"origin":"finpath_consultation_saved_v1"}'::jsonb
        )
        """,
        (memory_id, owner),
    )

    result = ensure(db, owner, memory_id, embedding)

    assert result["status"] == "not_found"
    embedding.embed.assert_not_called()

    stored = read_memory(db, owner, memory_id)

    assert stored[0] == "Existing saved plan"
    assert stored[3] is False


def test_embedding_failure_preserves_memory(
    db, owner, embedding
):
    memory_id = create_memory(
        db, owner, content="Original consultation"
    )

    embedding.embed.return_value = {
        "status": "failed"
    }

    result = ensure(db, owner, memory_id, embedding)

    assert result["status"] == "failed"

    stored = read_memory(db, owner, memory_id)

    assert stored[0] == "Original consultation"
    assert stored[3] is False


def test_failed_embedding_can_retry(db, owner, embedding):
    memory_id = create_memory(db, owner)

    successful_result = embedding.embed.return_value

    embedding.embed.side_effect = [
        {"status": "failed"},
        successful_result,
    ]

    first = ensure(db, owner, memory_id, embedding)
    second = ensure(db, owner, memory_id, embedding)

    assert first["status"] == "failed"
    assert second["status"] == "saved"
    assert read_memory(db, owner, memory_id)[3] is True


def test_updated_summary_reembedding(db, owner, embedding):
    memory_id = create_memory(db, owner)

    assert ensure(
        db, owner, memory_id, embedding
    )["status"] == "saved"

    updated = save(
        db,
        owner,
        [
            record(
                event_id="event_02",
                content="Updated consultation",
            )
        ],
        NOW + timedelta(seconds=1),
    )

    assert updated["status"] == "saved"
    assert updated["saved_memories"][0]["memory_id"] == memory_id

    assert read_memory(db, owner, memory_id)[3] is False

    embedding.embed.return_value["embedding"] = (
        [0.2] * DIMENSIONS
    )

    result = ensure(db, owner, memory_id, embedding)

    assert result["status"] == "saved"

    stored = read_memory(db, owner, memory_id)

    assert stored[0] == "Updated consultation"
    assert stored[1] == "event_02"
    assert stored[3] is True

    values = [
        float(value)
        for value in stored[5].strip("[]").split(",")
    ]

    assert values == pytest.approx([0.2] * DIMENSIONS)

    embedding.embed.assert_called_with(
        "Updated consultation"
    )


def test_stale_embedding_rejected(db, owner, embedding):
    memory_id = create_memory(db, owner)

    generated = embedding.embed.return_value

    def generate(content):
        assert content == "Initial consultation"

        result = save(
            db,
            owner,
            [
                record(
                    event_id="event_02",
                    content="New consultation",
                )
            ],
            NOW + timedelta(seconds=1),
        )

        assert result["status"] == "saved"

        return generated

    embedding.embed.side_effect = generate

    result = ensure(db, owner, memory_id, embedding)

    assert result["status"] == "skipped"

    stored = read_memory(db, owner, memory_id)

    assert stored[0] == "New consultation"
    assert stored[1] == "event_02"
    assert stored[3] is False


@pytest.mark.parametrize("memory_type", [
    "recommendation",
    "user_decision",
])
def test_history_embedding(
    db, owner, embedding, memory_type
):
    memory_id = create_memory(
        db, owner, memory_type=memory_type
    )

    result = ensure(db, owner, memory_id, embedding)

    assert result["status"] == "saved"
    assert read_memory(db, owner, memory_id)[4] == DIMENSIONS


def test_missing_memory(db, owner, embedding):
    result = ensure(
        db, owner, str(uuid4()), embedding
    )

    assert result["status"] == "not_found"
    embedding.embed.assert_not_called()
