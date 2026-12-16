from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

import psycopg
import pytest

from agent.memory.postgres_memory_writer import (
    save_memory_records,
    _save_summary,
    _save_history,
    _aggregate,
)


OWNER = "12345678-1234-1234-1234-123456789012"
NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
ORIGIN = "finpath_consultation_memory_v1"


def record(memory_type="consultation_summary"):
    return {
        "memory_type": memory_type,
        "consultation_id": "consultation_01",
        "event_id": "event_01",
        "content": "상담 결과",
        "source_ref": "advice_01",
        "target_ref": None,
        "metadata": {
            "origin": ORIGIN,
            "turn_id": "turn_01",
        },
    }


def metadata(at=NOW):
    return {
        "origin": ORIGIN,
        "event_at": at.isoformat(),
    }


def save(records=None, owner=OWNER, at=NOW):
    return save_memory_records(
        {},
        [record()] if records is None else records,
        authenticated_user_id=owner,
        event_at=at,
    )


def test_invalid_owner():
    assert save(owner="invalid")["status"] == "access_denied"


def test_invalid_batch():
    assert save(records=[{}])["status"] == "failed"


def test_naive_timestamp():
    assert save(
        at=NOW.replace(tzinfo=None)
    )["status"] == "failed"


def test_empty_batch():
    assert save(records=[])["status"] == "skipped"


def test_summary_insert():
    cur = MagicMock()
    cur.fetchone.side_effect = [None, ("memory_01",)]

    result = _save_summary(
        cur, OWNER, record(), metadata()
    )

    assert result["status"] == "inserted"


def test_summary_duplicate():
    cur = MagicMock()
    cur.fetchone.return_value = (
        "memory_01", "event_01", metadata()
    )

    result = _save_summary(
        cur, OWNER, record(), metadata()
    )

    assert result["status"] == "duplicate"
    assert cur.execute.call_count == 1


def test_summary_update():
    cur = MagicMock()
    cur.rowcount = 1
    cur.fetchone.return_value = (
        "memory_01",
        "event_00",
        metadata(NOW - timedelta(seconds=1)),
    )

    result = _save_summary(
        cur, OWNER, record(), metadata()
    )

    assert result["status"] == "updated"
    assert result["memory_id"] == "memory_01"


@pytest.mark.parametrize("offset", [0, 1])
def test_stale_summary_skipped(offset):
    cur = MagicMock()
    cur.fetchone.return_value = (
        "memory_01",
        "newer_event",
        metadata(NOW + timedelta(seconds=offset)),
    )

    result = _save_summary(
        cur, OWNER, record(), metadata()
    )

    assert result["status"] == "skipped"
    assert result["reason"] == "stale_event"
    assert cur.execute.call_count == 1


def test_summary_unknown_order():
    cur = MagicMock()
    cur.fetchone.return_value = (
        "memory_01",
        "event_00",
        {"origin": ORIGIN},
    )

    result = _save_summary(
        cur, OWNER, record(), metadata()
    )

    assert result["status"] == "skipped"


def test_other_origin_protected():
    cur = MagicMock()
    cur.fetchone.return_value = (
        "memory_01",
        "event_00",
        {"origin": "other"},
    )

    with pytest.raises(ValueError):
        _save_summary(
            cur, OWNER, record(), metadata()
        )


def test_summary_insert_conflict():
    cur = MagicMock()
    cur.fetchone.side_effect = [None, None]

    with pytest.raises(ValueError):
        _save_summary(
            cur, OWNER, record(), metadata()
        )


@pytest.mark.parametrize("memory_type", [
    "recommendation",
    "user_decision",
])
def test_history_insert(memory_type):
    cur = MagicMock()
    cur.fetchone.return_value = ("memory_01",)

    result = _save_history(
        cur, OWNER, record(memory_type), metadata()
    )

    assert result["status"] == "inserted"


def test_history_duplicate():
    cur = MagicMock()
    cur.fetchone.side_effect = [
        None,
        ("memory_01", metadata()),
    ]

    result = _save_history(
        cur, OWNER, record("recommendation"), metadata()
    )

    assert result["status"] == "duplicate"


def test_history_unexpected_conflict():
    cur = MagicMock()
    cur.fetchone.side_effect = [None, None]

    with pytest.raises(ValueError):
        _save_history(
            cur, OWNER, record("recommendation"), metadata()
        )


@pytest.mark.parametrize("statuses,expected", [
    (["inserted"], "saved"),
    (["updated", "inserted"], "saved"),
    (["duplicate"], "duplicate"),
    (["skipped"], "skipped"),
    (["skipped", "inserted"], "partial"),
    (["inserted", "duplicate"], "saved"),
])
def test_aggregate(statuses, expected):
    assert _aggregate([
        {"status": status}
        for status in statuses
    ]) == expected


@patch("agent.memory.postgres_memory_writer.psycopg.connect")
def test_batch_commit(connect):
    conn = connect.return_value.__enter__.return_value
    cur = conn.cursor.return_value.__enter__.return_value

    cur.fetchone.side_effect = [
        None,
        ("summary_01",),
        ("recommendation_01",),
    ]

    result = save(records=[
        record(),
        record("recommendation"),
    ])

    assert result["status"] == "saved"
    assert len(result["saved_memories"]) == 2
    conn.commit.assert_called_once()


@patch("agent.memory.postgres_memory_writer.psycopg.connect")
def test_connection_failure(connect):
    connect.side_effect = psycopg.OperationalError()

    result = save()

    assert result["status"] == "failed"


@patch("agent.memory.postgres_memory_writer.psycopg.connect")
def test_batch_failure_no_commit(connect):
    conn = connect.return_value.__enter__.return_value
    cur = conn.cursor.return_value.__enter__.return_value

    cur.fetchone.side_effect = [
        None,
        ("summary_01",),
        psycopg.OperationalError(),
    ]

    result = save(records=[
        record(),
        record("recommendation"),
    ])

    assert result["status"] == "failed"

    assert all(
        item["status"] == "failed"
        for item in result["saved_memories"]
    )

    conn.commit.assert_not_called()
