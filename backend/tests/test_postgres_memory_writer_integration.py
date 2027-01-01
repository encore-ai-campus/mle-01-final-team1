from datetime import date, datetime, timezone, timedelta
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pytest

from agent.memory.postgres_memory_service import PostgresMemoryService


pytestmark = pytest.mark.postgres

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
ORIGIN = "finpath_consultation_memory_v1"


class SavepointConnection:
    """Keep service commits inside a real PostgreSQL savepoint."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.transaction = self.conn.transaction()
        self.transaction.__enter__()
        return self

    def __exit__(self, exc_type, exc, traceback):
        return self.transaction.__exit__(
            exc_type, exc, traceback
        )

    def cursor(self, *args, **kwargs):
        return self.conn.cursor(*args, **kwargs)

    def commit(self):
        # The savepoint is released on context exit.
        # The outer transaction is never committed.
        pass


def create_test_user(conn, user_id):
    conn.execute(
        """
        INSERT INTO public.users (
            id, email, nickname, password_hash, birth_date
        )
        VALUES (%s, %s, %s, %s, %s)
        """,
        (
            user_id,
            f"memory-fixture-{user_id}@example.com",
            "memory-fixture",
            "test-memory-fixture-hash",
            date(2000, 1, 1),
        ),
    )


@pytest.fixture
def db(owner):
    service = PostgresMemoryService()

    with psycopg.connect(**service.connection_config) as conn:
        conn.execute("BEGIN")
        create_test_user(conn, owner)

        try:
            with patch(
                "agent.memory.postgres_memory_writer.psycopg.connect",
                side_effect=lambda **kwargs: SavepointConnection(conn),
            ):
                yield service, conn
        finally:
            conn.rollback()


@pytest.fixture
def owner():
    return str(uuid4())


def ensure_test_user(db, user_id):
    _, conn = db
    create_test_user(conn, user_id)


def record(
    memory_type="consultation_summary",
    event_id="event_01",
    content="Initial consultation",
):
    return {
        "memory_type": memory_type,
        "consultation_id": "consultation_01",
        "event_id": event_id,
        "content": content,
        "source_ref": f"advice_{event_id}",
        "target_ref": None,
        "metadata": {
            "origin": ORIGIN,
            "turn_id": f"turn_{event_id}",
        },
    }


def save(db, owner, records, at=NOW):
    service, _ = db

    return service.save_memory_records(
        records,
        authenticated_user_id=owner,
        event_at=at,
    )


def rows(db, owner):
    _, conn = db

    return conn.execute(
        """
        SELECT memory_id, memory_type, event_id,
               content, metadata, embedding IS NULL
        FROM public.memories
        WHERE user_id = %s
        ORDER BY memory_type, event_id
        """,
        (owner,),
    ).fetchall()


def test_summary_insert(db, owner):
    result = save(db, owner, [record()])

    assert result["status"] == "saved"
    assert result["saved_memories"][0]["status"] == "inserted"

    stored = rows(db, owner)

    assert len(stored) == 1
    assert stored[0][3] == "Initial consultation"
    assert stored[0][4]["origin"] == ORIGIN


def test_summary_update(db, owner):
    first = save(db, owner, [record()])

    second = save(
        db, owner,
        [record(event_id="event_02", content="Updated consultation")],
        NOW + timedelta(seconds=1),
    )

    assert second["status"] == "saved"
    assert second["saved_memories"][0]["status"] == "updated"

    assert (
        first["saved_memories"][0]["memory_id"]
        == second["saved_memories"][0]["memory_id"]
    )

    stored = rows(db, owner)

    assert len(stored) == 1
    assert stored[0][2] == "event_02"
    assert stored[0][3] == "Updated consultation"


def test_duplicate_summary(db, owner):
    first = save(db, owner, [record()])
    second = save(db, owner, [record()])

    assert first["status"] == "saved"
    assert second["status"] == "duplicate"
    assert len(rows(db, owner)) == 1


def test_stale_event(db, owner):
    save(
        db, owner,
        [record(event_id="event_02", content="Latest summary")],
        NOW + timedelta(seconds=1),
    )

    result = save(db, owner, [record()], NOW)

    assert result["status"] == "skipped"
    assert rows(db, owner)[0][3] == "Latest summary"


@pytest.mark.parametrize("memory_type", [
    "recommendation",
    "user_decision",
])
def test_history_append(db, owner, memory_type):
    first = save(db, owner, [record(memory_type)])

    second = save(
        db, owner,
        [record(memory_type, event_id="event_02")],
        NOW + timedelta(seconds=1),
    )

    assert first["status"] == "saved"
    assert second["status"] == "saved"
    assert len(rows(db, owner)) == 2


@pytest.mark.parametrize("memory_type", [
    "recommendation",
    "user_decision",
])
def test_history_duplicate(db, owner, memory_type):
    first = save(db, owner, [record(memory_type)])
    second = save(db, owner, [record(memory_type)])

    assert first["status"] == "saved"
    assert second["status"] == "duplicate"
    assert len(rows(db, owner)) == 1


def test_user_isolation(db, owner):
    other_owner = str(uuid4())
    ensure_test_user(db, other_owner)

    save(db, owner, [record(content="Owner A")])
    save(db, other_owner, [record(content="Owner B")])

    result = save(
        db, other_owner,
        [record(event_id="event_02", content="Updated B")],
        NOW + timedelta(seconds=1),
    )

    assert result["status"] == "saved"
    assert rows(db, owner)[0][3] == "Owner A"
    assert rows(db, other_owner)[0][3] == "Updated B"


def test_deleted_user_cannot_save_memory(db, owner):
    _, conn = db
    conn.execute(
        "DELETE FROM public.users WHERE id = %s",
        (owner,),
    )

    result = save(db, owner, [record()])

    assert result["status"] == "failed"
    assert rows(db, owner) == []


def test_batch_save(db, owner):
    result = save(db, owner, [
        record(),
        record("recommendation"),
        record("user_decision"),
    ])

    assert result["status"] == "saved"
    assert len(result["saved_memories"]) == 3
    assert len(rows(db, owner)) == 3


def test_batch_rollback(db, owner):
    # PostgreSQL rejects a NUL character in a TEXT value.
    result = save(db, owner, [
        record(),
        record("recommendation", content="invalid\x00text"),
    ])

    assert result["status"] == "failed"
    assert rows(db, owner) == []


def test_existing_memory_preserved(db, owner):
    _, conn = db

    conn.execute(
        """
        INSERT INTO public.memories (
            memory_id, user_id, memory_type,
            content, source_ref, metadata
        )
        VALUES (%s, %s, 'user_preference',
                'Existing saved item', 'legacy_ref',
                '{"origin":"finpath_consultation_saved_v1"}'::jsonb)
        """,
        (str(uuid4()), owner),
    )

    result = save(db, owner, [record()])

    assert result["status"] == "saved"

    stored = rows(db, owner)

    assert len(stored) == 2

    legacy = next(
        row for row in stored
        if row[1] == "user_preference"
    )

    assert legacy[3] == "Existing saved item"


def test_summary_embedding_reset(db, owner):
    _, conn = db

    first = save(db, owner, [record()])

    assert first["status"] == "saved"

    vector = "[" + ",".join(["0.1"] * 1536) + "]"

    conn.execute(
        """
        UPDATE public.memories
        SET embedding = %s::extensions.vector
        WHERE user_id = %s
          AND memory_type = 'consultation_summary'
        """,
        (vector, owner),
    )

    assert rows(db, owner)[0][5] is False

    result = save(
        db, owner,
        [record(event_id="event_02")],
        NOW + timedelta(seconds=1),
    )

    assert result["status"] == "saved"
    assert rows(db, owner)[0][5] is True

