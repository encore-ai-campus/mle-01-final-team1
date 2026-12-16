from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import psycopg
import pytest

from agent.memory.postgres_memory_search import (
    search_consultation_memories,
)
from agent.memory.memory_record_policy import MEMORY_ORIGIN


OWNER = str(uuid4())
MEMORY_ID = str(uuid4())
NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)


def request(**kwargs):
    return {
        "purpose": "이전 상담 확인",
        "search_mode": "metadata",
        **kwargs,
    }


def memory_row():
    return {
        "memory_id": MEMORY_ID,
        "memory_type": "consultation_summary",
        "consultation_id": "consultation_01",
        "event_id": "event_01",
        "content": "적금 상담",
        "source_ref": "advice_01",
        "target_ref": None,
        "metadata": {
            "origin": MEMORY_ORIGIN,
            "event_at": NOW.isoformat(),
        },
        "created_at": NOW,
        "event_at": NOW.isoformat(),
    }


@pytest.fixture
def database():
    with patch(
        "agent.memory.postgres_memory_search.psycopg.connect"
    ) as connect:

        conn = connect.return_value.__enter__.return_value

        cursor = (
            conn.cursor.return_value.__enter__.return_value
        )

        cursor.fetchall.return_value = [memory_row()]

        yield connect, cursor


def search(value, owner=OWNER):
    return search_consultation_memories(
        {},
        value,
        authenticated_user_id=owner,
    )


def executed_query(cursor):
    return cursor.execute.call_args.args


def test_metadata_search(database):
    _, cursor = database

    result = search(request())

    assert result["retrieval_status"] == "found"
    assert result["search_mode"] == "metadata"
    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["memory_id"] == MEMORY_ID

    cursor.fetchall.assert_called_once()


def test_user_and_origin_filters(database):
    _, cursor = database

    search(request())

    sql, params = executed_query(cursor)

    assert "user_id = %s" in sql
    assert "metadata->>'origin' = %s" in sql
    assert params[0] == OWNER
    assert params[1] == MEMORY_ORIGIN


def test_memory_type_filter(database):
    _, cursor = database

    search(request(memory_types=["recommendation"]))

    sql, params = executed_query(cursor)

    assert "memory_type = ANY(%s)" in sql
    assert params[2] == ["recommendation"]


def test_consultation_event_filters(database):
    _, cursor = database

    search(request(
        consultation_id="consultation_01",
        event_id="event_01",
    ))

    sql, params = executed_query(cursor)

    assert "consultation_id = %s" in sql
    assert "event_id = %s" in sql
    assert "consultation_01" in params
    assert "event_01" in params


def test_latest_event_order(database):
    _, cursor = database

    search(request())

    sql, _ = executed_query(cursor)

    assert "(metadata->>'event_at')::timestamptz DESC" in sql


def test_search_limit(database):
    _, cursor = database

    search(request(limit=3))

    sql, params = executed_query(cursor)

    assert "LIMIT %s" in sql
    assert params[-1] == 3


def test_keyword_search(database):
    _, cursor = database

    result = search(request(
        search_mode="keyword",
        query="청년도약계좌",
    ))

    sql, params = executed_query(cursor)

    assert result["retrieval_status"] == "found"
    assert result["search_mode"] == "keyword"
    assert "POSITION(LOWER(%s) IN LOWER(content))" in sql
    assert "청년도약계좌" in params


def test_keyword_parameterized(database):
    _, cursor = database

    keyword = "' OR 1=1 --"

    search(request(
        search_mode="keyword",
        query=keyword,
    ))

    sql, params = executed_query(cursor)

    assert keyword not in sql
    assert keyword in params


def test_no_match(database):
    _, cursor = database

    cursor.fetchall.return_value = []

    result = search(request())

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved"] == []


@pytest.mark.parametrize("owner", [
    None,
    "",
    "invalid-user",
])
def test_invalid_owner(database, owner):
    connect, _ = database

    result = search(request(), owner)

    assert result["retrieval_status"] == "access_denied"
    connect.assert_not_called()


def test_invalid_request(database):
    connect, _ = database

    result = search(request(limit=100))

    assert result["retrieval_status"] == "failed"
    assert result["reason"] == "invalid_search_request"

    connect.assert_not_called()


@pytest.mark.parametrize("mode", [
    "semantic",
    "hybrid",
])
def test_vector_search_dispatch(database, mode):
    connect, _ = database

    with patch(
        "agent.memory.postgres_memory_vector_search.search_vector_memories"
    ) as vector_search:

        vector_search.return_value = {
            "retrieval_status": "found",
            "retrieved": [],
            "search_mode": mode,
        }

        result = search(request(
            search_mode=mode,
            query="적금",
        ))

        assert result["retrieval_status"] == "found"
        assert result["search_mode"] == mode

        vector_search.assert_called_once()

        args = vector_search.call_args.args

        assert args[1]["query"] == "적금"
        assert args[2] == OWNER

    connect.assert_not_called()


def test_database_failure(database):
    connect, _ = database

    connect.side_effect = psycopg.OperationalError(
        "Database unavailable"
    )

    result = search(request())

    assert result["retrieval_status"] == "failed"
    assert result["reason"] == "memory_search_failed"
    assert result["retrieved"] == []


def test_serialized_memory(database):
    result = search(request())
    memory = result["retrieved"][0]

    assert memory["created_at"] == NOW.isoformat()
    assert memory["event_at"] == NOW.isoformat()
    assert memory["consultation_id"] == "consultation_01"
    assert memory["event_id"] == "event_01"
    assert memory["metadata"]["origin"] == MEMORY_ORIGIN
    assert "similarity_score" not in memory

