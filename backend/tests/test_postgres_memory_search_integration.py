from datetime import timedelta
from uuid import uuid4

import pytest

from test_postgres_memory_writer_integration import (
    db as db_fixture,
    ensure_test_user,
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


def search(db, owner, **kwargs):
    service, _ = db

    request = {
        "purpose": "이전 상담 확인",
        "search_mode": "metadata",
        **kwargs,
    }

    return service.search_consultation_memories(
        request,
        authenticated_user_id=owner,
    )


def store(db, owner, records, at=NOW):
    result = save(db, owner, records, at)

    assert result["status"] == "saved"

    return result


def test_metadata_search(db, owner):
    store(db, owner, [
        record(content="적금 상담"),
        record("recommendation", content="적금 추천"),
        record("user_decision", content="가입 검토"),
    ])

    result = search(db, owner)

    assert result["retrieval_status"] == "found"
    assert len(result["retrieved"]) == 3

    assert {
        item["memory_type"]
        for item in result["retrieved"]
    } == {
        "consultation_summary",
        "recommendation",
        "user_decision",
    }


def test_user_isolation(db, owner):
    other_owner = str(uuid4())
    ensure_test_user(db, other_owner)

    store(db, owner, [
        record(content="Owner A")
    ])

    store(db, other_owner, [
        record(content="Owner B")
    ])

    result = search(db, owner)

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["content"] == "Owner A"


def test_memory_type_filter(db, owner):
    store(db, owner, [
        record(),
        record("recommendation"),
        record("user_decision"),
    ])

    result = search(
        db, owner,
        memory_types=["recommendation"],
    )

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["memory_type"] == "recommendation"


def test_consultation_filter(db, owner):
    first = record(content="First consultation")
    second = record(content="Second consultation")

    second["consultation_id"] = "consultation_02"

    store(db, owner, [first])
    store(db, owner, [second])

    result = search(
        db, owner,
        consultation_id="consultation_02",
    )

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["content"] == "Second consultation"


def test_event_filter(db, owner):
    store(db, owner, [
        record("recommendation", event_id="event_01")
    ])

    store(db, owner, [
        record("recommendation", event_id="event_02")
    ], NOW + timedelta(seconds=1))

    result = search(
        db, owner,
        event_id="event_02",
    )

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["event_id"] == "event_02"


def test_latest_event_order(db, owner):
    store(db, owner, [
        record("recommendation", event_id="event_02")
    ], NOW + timedelta(seconds=2))

    store(db, owner, [
        record("recommendation", event_id="event_01")
    ], NOW)

    result = search(db, owner)

    assert [
        item["event_id"]
        for item in result["retrieved"]
    ] == ["event_02", "event_01"]


def test_updated_summary_order(db, owner):
    store(db, owner, [
        record(event_id="event_01")
    ])

    store(db, owner, [
        record("recommendation", event_id="event_02")
    ], NOW + timedelta(seconds=1))

    store(db, owner, [
        record(
            event_id="event_03",
            content="Updated summary",
        )
    ], NOW + timedelta(seconds=2))

    result = search(db, owner)

    assert len(result["retrieved"]) == 2
    assert result["retrieved"][0]["event_id"] == "event_03"
    assert result["retrieved"][0]["content"] == "Updated summary"


def test_search_limit(db, owner):
    for index in range(5):
        store(db, owner, [
            record(
                "recommendation",
                event_id=f"event_{index}",
            )
        ], NOW + timedelta(seconds=index))

    result = search(db, owner, limit=2)

    assert len(result["retrieved"]) == 2

    assert [
        item["event_id"]
        for item in result["retrieved"]
    ] == ["event_4", "event_3"]


def test_keyword_search(db, owner):
    store(db, owner, [
        record(
            "recommendation",
            content="청년도약계좌 추천",
        ),
        record(
            "consultation_summary",
            content="주거지원 정책 상담",
        ),
    ])

    result = search(
        db, owner,
        search_mode="keyword",
        query="청년도약계좌",
    )

    assert result["retrieval_status"] == "found"
    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["content"] == "청년도약계좌 추천"


def test_keyword_case_insensitive(db, owner):
    store(db, owner, [
        record(content="Savings Plan")
    ])

    result = search(
        db, owner,
        search_mode="keyword",
        query="savings",
    )

    assert result["retrieval_status"] == "found"
    assert len(result["retrieved"]) == 1


def test_keyword_with_type_filter(db, owner):
    store(db, owner, [
        record(content="적금 상담"),
        record("recommendation", content="적금 추천"),
    ])

    result = search(
        db, owner,
        search_mode="keyword",
        query="적금",
        memory_types=["recommendation"],
    )

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["content"] == "적금 추천"


def test_keyword_sql_injection(db, owner):
    store(db, owner, [
        record(content="적금 상담")
    ])

    result = search(
        db, owner,
        search_mode="keyword",
        query="' OR 1=1 --",
    )

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved"] == []


def test_legacy_origin_excluded(db, owner):
    _, conn = db

    store(db, owner, [
        record(content="Automatic memory")
    ])

    conn.execute(
        """
        INSERT INTO public.memories (
            memory_id, user_id, memory_type,
            consultation_id, event_id,
            content, source_ref, metadata
        )
        VALUES (
            %s, %s, 'user_decision',
            'legacy_consultation', 'legacy_event',
            'Existing saved plan', 'legacy_ref',
            '{"origin":"finpath_consultation_saved_v1",
              "event_at":"2026-12-15T00:00:00+00:00"}'::jsonb
        )
        """,
        (str(uuid4()), owner),
    )

    result = search(db, owner)

    assert len(result["retrieved"]) == 1
    assert result["retrieved"][0]["content"] == "Automatic memory"
    assert result["retrieved"][0]["metadata"]["origin"] == ORIGIN


def test_no_match(db, owner):
    result = search(db, owner)

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved"] == []


def test_keyword_no_match(db, owner):
    store(db, owner, [
        record(content="적금 상담")
    ])

    result = search(
        db, owner,
        search_mode="keyword",
        query="주택담보대출",
    )

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved"] == []


def test_invalid_owner(db, owner):
    result = search(db, "invalid-user")

    assert result["retrieval_status"] == "access_denied"
    assert result["retrieved"] == []
