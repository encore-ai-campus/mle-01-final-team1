from unittest.mock import MagicMock, patch
from uuid import uuid4

import psycopg
import pytest

from agent.memory.postgres_memory_embedding import (
    ensure_memory_embedding,
)
from agent.memory.memory_embedding import (
    EMBEDDING_MODEL,
    DIMENSIONS,
)
from agent.memory.memory_record_policy import MEMORY_ORIGIN


OWNER = str(uuid4())
MEMORY_ID = str(uuid4())
CONTENT = "적금 추천 상담 결과"
CONFIG = {}


@pytest.fixture
def setup():
    reader = MagicMock()
    writer = MagicMock()

    read_cursor = reader.__enter__.return_value.cursor.return_value.__enter__.return_value
    write_cursor = writer.__enter__.return_value.cursor.return_value.__enter__.return_value

    read_cursor.fetchone.return_value = (
        "event_01",
        CONTENT,
        False,
        {"origin": MEMORY_ORIGIN},
    )

    write_cursor.rowcount = 1

    embedding = MagicMock()
    embedding.embed.return_value = {
        "status": "completed",
        "model": EMBEDDING_MODEL,
        "dimensions": DIMENSIONS,
        "embedding": [0.1] * DIMENSIONS,
    }

    with patch(
        "agent.memory.postgres_memory_embedding.psycopg.connect",
        side_effect=[reader, writer],
    ) as connect:
        yield connect, read_cursor, write_cursor, embedding


def run(embedding, owner=OWNER, memory_id=MEMORY_ID):
    return ensure_memory_embedding(
        CONFIG,
        memory_id,
        authenticated_user_id=owner,
        embedding_service=embedding,
    )


def test_save_embedding(setup):
    connect, reader, writer, embedding = setup

    result = run(embedding)

    assert result["status"] == "saved"
    assert connect.call_count == 2
    embedding.embed.assert_called_once_with(CONTENT)


def test_existing_embedding_skips_api(setup):
    connect, reader, writer, embedding = setup

    reader.fetchone.return_value = (
        "event_01",
        CONTENT,
        True,
        {
            "origin": MEMORY_ORIGIN,
            "embedding_model": EMBEDDING_MODEL,
            "embedding_dimensions": DIMENSIONS,
        },
    )

    assert run(embedding)["status"] == "unchanged"
    embedding.embed.assert_not_called()
    assert connect.call_count == 1


def test_memory_not_found(setup):
    connect, reader, writer, embedding = setup
    reader.fetchone.return_value = None

    assert run(embedding)["status"] == "not_found"
    embedding.embed.assert_not_called()


@pytest.mark.parametrize("owner", [None, "", "invalid"])
def test_invalid_owner(setup, owner):
    connect, reader, writer, embedding = setup

    assert run(embedding, owner=owner)["status"] == "access_denied"
    connect.assert_not_called()
    embedding.embed.assert_not_called()


def test_invalid_memory_id(setup):
    connect, reader, writer, embedding = setup

    assert run(embedding, memory_id="invalid")["status"] == "failed"
    connect.assert_not_called()


def test_embedding_failure(setup):
    connect, reader, writer, embedding = setup

    embedding.embed.return_value = {"status": "failed"}

    assert run(embedding)["status"] == "failed"
    assert connect.call_count == 1
    writer.execute.assert_not_called()


def test_embedding_exception(setup):
    connect, reader, writer, embedding = setup

    embedding.embed.side_effect = RuntimeError()

    assert run(embedding)["status"] == "failed"
    writer.execute.assert_not_called()


def test_invalid_vector(setup):
    connect, reader, writer, embedding = setup

    embedding.embed.return_value["embedding"] = [0.1]

    assert run(embedding)["status"] == "failed"
    writer.execute.assert_not_called()


def test_wrong_model(setup):
    connect, reader, writer, embedding = setup

    embedding.embed.return_value["model"] = "other-model"

    assert run(embedding)["status"] == "failed"
    writer.execute.assert_not_called()


def test_wrong_dimensions(setup):
    connect, reader, writer, embedding = setup

    embedding.embed.return_value["dimensions"] = 100

    assert run(embedding)["status"] == "failed"
    writer.execute.assert_not_called()


def test_memory_changed_during_embedding(setup):
    connect, reader, writer, embedding = setup

    writer.rowcount = 0

    result = run(embedding)

    assert result["status"] == "skipped"
    assert result["reason"] == "memory_changed_or_already_embedded"


def test_read_failure(setup):
    connect, reader, writer, embedding = setup

    reader.execute.side_effect = psycopg.OperationalError()

    result = run(embedding)

    assert result["reason"] == "memory_read_failed"
    embedding.embed.assert_not_called()


def test_write_failure(setup):
    connect, reader, writer, embedding = setup

    writer.execute.side_effect = psycopg.OperationalError()

    result = run(embedding)

    assert result["reason"] == "embedding_write_failed"


def test_read_owner_and_origin_filter(setup):
    connect, reader, writer, embedding = setup

    run(embedding)

    sql, params = reader.execute.call_args.args

    assert "user_id = %s" in sql
    assert "metadata->>'origin' = %s" in sql
    assert params == (MEMORY_ID, OWNER, MEMORY_ORIGIN)


def test_update_checks_original_memory(setup):
    connect, reader, writer, embedding = setup

    run(embedding)

    sql, params = writer.execute.call_args.args

    assert "user_id = %s" in sql
    assert "event_id = %s" in sql
    assert "content = %s" in sql
    assert "metadata->>'origin' = %s" in sql
    assert params[2:7] == (
        MEMORY_ID,
        OWNER,
        "event_01",
        CONTENT,
        MEMORY_ORIGIN,
    )


def test_embedding_model_change(setup):
    connect, reader, writer, embedding = setup

    reader.fetchone.return_value = (
        "event_01",
        CONTENT,
        True,
        {
            "origin": MEMORY_ORIGIN,
            "embedding_model": "old-model",
            "embedding_dimensions": DIMENSIONS,
        },
    )

    assert run(embedding)["status"] == "saved"
    embedding.embed.assert_called_once_with(CONTENT)


def test_missing_event_id(setup):
    connect, reader, writer, embedding = setup

    reader.fetchone.return_value = (
        None,
        CONTENT,
        False,
        {"origin": MEMORY_ORIGIN},
    )

    assert run(embedding)["status"] == "failed"
    embedding.embed.assert_not_called()


def test_read_transaction_closed_before_embedding(setup):
    connect, reader, writer, embedding = setup

    read_connection = connect.side_effect

    def generate(content):
        assert connect.call_count == 1
        return {
            "status": "completed",
            "model": EMBEDDING_MODEL,
            "dimensions": DIMENSIONS,
            "embedding": [0.1] * DIMENSIONS,
        }

    embedding.embed.side_effect = generate

    assert run(embedding)["status"] == "saved"
    assert connect.call_count == 2
