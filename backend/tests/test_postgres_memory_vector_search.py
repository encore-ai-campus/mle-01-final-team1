from unittest.mock import MagicMock, patch

import psycopg
import pytest

from agent.memory.postgres_memory_search import (
    search_consultation_memories,
)
from agent.memory.memory_embedding import (
    EMBEDDING_MODEL,
    DIMENSIONS,
)
from agent.memory.memory_record_policy import MEMORY_ORIGIN

from test_postgres_memory_search import (
    OWNER,
    memory_row,
)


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


@pytest.fixture
def database():
    with patch(
        "agent.memory.postgres_memory_vector_search.psycopg.connect"
    ) as connect:

        conn = connect.return_value.__enter__.return_value
        cursor = conn.cursor.return_value.__enter__.return_value

        cursor.fetchall.return_value = [
            {
                **memory_row(),
                "similarity_score": 0.85,
            }
        ]

        yield connect, cursor


def search(embedding, owner=OWNER, **kwargs):
    request = {
        "purpose": "이전 저축 상담 확인",
        "search_mode": "semantic",
        "query": "목돈 마련",
        **kwargs,
    }

    return search_consultation_memories(
        {},
        request,
        authenticated_user_id=owner,
        embedding_service=embedding,
    )


@pytest.mark.parametrize("mode", ["semantic", "hybrid"])
def test_vector_search(database, embedding, mode):
    result = search(embedding, search_mode=mode)

    assert result["retrieval_status"] == "found"
    assert result["search_mode"] == mode
    assert result["retrieved"][0]["similarity_score"] == 0.85

    embedding.embed.assert_called_once_with("목돈 마련")


def test_search_filters(database, embedding):
    _, cursor = database

    search(
        embedding,
        memory_types=["recommendation"],
        consultation_id="consultation_01",
        event_id="event_01",
        limit=3,
    )

    sql, params = cursor.execute.call_args.args

    assert "user_id = %s" in sql
    assert "metadata->>'origin' = %s" in sql
    assert "memory_type = ANY(%s)" in sql
    assert "consultation_id = %s" in sql
    assert "event_id = %s" in sql

    assert OWNER in params
    assert MEMORY_ORIGIN in params
    assert ["recommendation"] in params
    assert "consultation_01" in params
    assert "event_01" in params
    assert params[-1] == 3


def test_embedding_filters(database, embedding):
    _, cursor = database

    search(embedding)

    sql, params = cursor.execute.call_args.args

    assert "embedding IS NOT NULL" in sql
    assert "metadata->>'embedding_model' = %s" in sql
    assert "metadata->>'embedding_dimensions' = %s" in sql
    assert "extensions.vector_dims(embedding)" in sql
    assert "extensions.vector_norm(embedding)" in sql

    assert EMBEDDING_MODEL in params
    assert str(DIMENSIONS) in params
    assert DIMENSIONS in params


def test_cosine_similarity_order(database, embedding):
    _, cursor = database

    search(embedding)

    sql, _ = cursor.execute.call_args.args

    assert "OPERATOR(extensions.<=>)" in sql
    assert "similarity_score DESC" in sql
    assert "memory_id ASC" in sql


def test_embedding_failure(database, embedding):
    connect, _ = database

    embedding.embed.return_value = {
        "status": "failed",
    }

    result = search(embedding)

    assert result["retrieval_status"] == "failed"
    assert result["reason"] == "query_embedding_failed"

    connect.assert_not_called()


def test_embedding_exception(database, embedding):
    connect, _ = database

    embedding.embed.side_effect = RuntimeError()

    result = search(embedding)

    assert result["retrieval_status"] == "failed"
    connect.assert_not_called()


@pytest.mark.parametrize("field,value", [
    ("model", "wrong-model"),
    ("dimensions", 100),
    ("embedding", [0.1]),
    ("embedding", [0.0] * DIMENSIONS),
    ("embedding", [float("nan")] * DIMENSIONS),
])
def test_invalid_embedding(database, embedding, field, value):
    connect, _ = database

    embedding.embed.return_value[field] = value

    result = search(embedding)

    assert result["retrieval_status"] == "failed"
    connect.assert_not_called()


def test_invalid_owner(database, embedding):
    connect, _ = database

    result = search(embedding, owner="invalid")

    assert result["retrieval_status"] == "access_denied"

    embedding.embed.assert_not_called()
    connect.assert_not_called()


def test_invalid_request(database, embedding):
    connect, _ = database

    result = search(embedding, limit=100)

    assert result["retrieval_status"] == "failed"

    embedding.embed.assert_not_called()
    connect.assert_not_called()


def test_no_match(database, embedding):
    _, cursor = database

    cursor.fetchall.return_value = []

    result = search(embedding)

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved"] == []


def test_database_failure(database, embedding):
    connect, _ = database

    connect.side_effect = psycopg.OperationalError()

    result = search(embedding)

    assert result["retrieval_status"] == "failed"
    assert result["reason"] == "vector_search_failed"


@pytest.mark.parametrize("score", [
    float("nan"),
    float("inf"),
    1.5,
    -1.5,
    None,
])
def test_invalid_similarity(database, embedding, score):
    _, cursor = database

    cursor.fetchall.return_value = [
        {
            **memory_row(),
            "similarity_score": score,
        }
    ]

    result = search(embedding)

    assert result["retrieval_status"] == "failed"
    assert result["retrieved"] == []


@pytest.mark.parametrize("score,expected", [
    (1.0, 1.0),
    (0.0, 0.0),
    (-1.0, -1.0),
    (1.0000001, 1.0),
    (-1.0000001, -1.0),
])
def test_similarity_boundaries(
    database, embedding, score, expected
):
    _, cursor = database

    cursor.fetchall.return_value = [
        {
            **memory_row(),
            "similarity_score": score,
        }
    ]

    result = search(embedding)

    assert result["retrieval_status"] == "found"
    assert result["retrieved"][0]["similarity_score"] == expected


@pytest.mark.parametrize("mode", ["metadata", "keyword"])
def test_non_vector_search_skips_embedding(
    database, embedding, mode
):
    request = {
        "purpose": "이전 상담 확인",
        "search_mode": mode,
    }

    if mode == "keyword":
        request["query"] = "적금"

    result = search_consultation_memories(
        {},
        request,
        authenticated_user_id=OWNER,
        embedding_service=embedding,
    )

    assert result["retrieval_status"] == "found"
    embedding.embed.assert_not_called()
