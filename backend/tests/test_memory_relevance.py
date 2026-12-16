from copy import deepcopy

import pytest

from agent.memory.memory_relevance import (
    select_relevant_memories,
)
from agent.memory.memory_record_policy import MEMORY_ORIGIN


def request(**kwargs):
    return {
        "purpose": "이전 저축 상담 확인",
        "search_mode": "semantic",
        "query": "목돈 마련",
        **kwargs,
    }


def memory(memory_id="memory_01", score=0.8, **kwargs):
    return {
        "memory_id": memory_id,
        "memory_type": "consultation_summary",
        "consultation_id": "consultation_01",
        "event_id": "event_01",
        "content": "적금과 목돈 마련 상담",
        "source_ref": "advice_01",
        "target_ref": None,
        "created_at": "2026-12-15T00:00:00+00:00",
        "event_at": "2026-12-15T00:00:00+00:00",
        "metadata": {"origin": MEMORY_ORIGIN},
        "similarity_score": score,
        **kwargs,
    }


def search_result(items, mode="semantic", status="found"):
    return {
        "retrieval_status": status,
        "retrieved": items,
        "search_mode": mode,
    }


def select(items, **kwargs):
    return select_relevant_memories(
        request(),
        search_result(items),
        **kwargs,
    )


def test_relevant_memory():
    result = select([memory()])

    assert result["retrieval_status"] == "found"
    assert len(result["retrieved_memories"]) == 1


@pytest.mark.parametrize("score", [
    -1.0,
    0.0,
    0.3,
    0.4999,
])
def test_low_similarity_excluded(score):
    result = select([memory(score=score)])

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved_memories"] == []


@pytest.mark.parametrize("score", [0.5, 0.8, 1.0])
def test_similarity_threshold(score):
    result = select([memory(score=score)])

    assert result["retrieval_status"] == "found"


def test_custom_threshold():
    result = select(
        [memory(score=0.8)],
        similarity_threshold=0.9,
    )

    assert result["retrieval_status"] == "no_match"


def test_context_limit():
    items = [
        memory(memory_id=f"memory_{i}")
        for i in range(5)
    ]

    result = select(items)

    assert len(result["retrieved_memories"]) == 3


def test_custom_context_limit():
    items = [
        memory(memory_id=f"memory_{i}")
        for i in range(5)
    ]

    result = select(items, context_limit=2)

    assert len(result["retrieved_memories"]) == 2


def test_request_limit():
    result = select_relevant_memories(
        request(limit=1),
        search_result([
            memory("memory_01"),
            memory("memory_02"),
        ]),
    )

    assert len(result["retrieved_memories"]) == 1


def test_duplicate_memory():
    result = select([memory(), memory()])

    assert len(result["retrieved_memories"]) == 1


def test_preserve_search_order():
    result = select([
        memory("memory_03", score=0.9),
        memory("memory_01", score=0.8),
        memory("memory_02", score=0.7),
    ])

    assert [
        item["memory_id"]
        for item in result["retrieved_memories"]
    ] == ["memory_03", "memory_01", "memory_02"]


@pytest.mark.parametrize("status", [
    "expired",
    "superseded",
    "deleted",
    "inactive",
    "revoked",
])
def test_inactive_memory_excluded(status):
    result = select([
        memory(metadata={
            "origin": MEMORY_ORIGIN,
            "status": status,
        })
    ])

    assert result["retrieval_status"] == "no_match"


def test_legacy_memory_excluded():
    result = select([
        memory(metadata={"origin": "legacy"})
    ])

    assert result["retrieval_status"] == "no_match"


def test_preference_excluded():
    result = select([
        memory(memory_type="user_preference")
    ])

    assert result["retrieval_status"] == "no_match"


def test_memory_type_filter():
    result = select_relevant_memories(
        request(memory_types=["recommendation"]),
        search_result([memory()]),
    )

    assert result["retrieval_status"] == "no_match"


@pytest.mark.parametrize("field", [
    "consultation_id",
    "event_id",
])
def test_scope_filter(field):
    result = select_relevant_memories(
        request(**{field: "other_id"}),
        search_result([memory()]),
    )

    assert result["retrieval_status"] == "no_match"


def test_metadata_search():
    item = memory()
    item.pop("similarity_score")

    result = select_relevant_memories(
        {
            "purpose": "최근 상담 확인",
            "search_mode": "metadata",
        },
        search_result([item], mode="metadata"),
    )

    assert result["retrieval_status"] == "found"


@pytest.mark.parametrize("query,expected", [
    ("적금", "found"),
    ("주택담보대출", "no_match"),
])
def test_keyword_relevance(query, expected):
    item = memory()
    item.pop("similarity_score")

    result = select_relevant_memories(
        request(search_mode="keyword", query=query),
        search_result([item], mode="keyword"),
    )

    assert result["retrieval_status"] == expected


def test_context_contract_projection():
    result = select([memory()])

    item = result["retrieved_memories"][0]

    assert "event_id" not in item
    assert "created_at" not in item
    assert "event_at" not in item

    assert item["metadata"]["event_id"] == "event_01"
    assert "created_at" in item["metadata"]
    assert "event_at" in item["metadata"]
    assert item["similarity_score"] == 0.8


@pytest.mark.parametrize("status", [
    "failed",
    "no_match",
    "access_denied",
])
def test_search_status_preserved(status):
    result = select_relevant_memories(
        request(),
        search_result([], status=status),
    )

    assert result["retrieval_status"] == status
    assert result["retrieved_memories"] == []


@pytest.mark.parametrize("score", [
    None,
    True,
    float("nan"),
    float("inf"),
    1.5,
])
def test_invalid_similarity(score):
    result = select([memory(score=score)])

    assert result["retrieval_status"] == "failed"


def test_search_mode_mismatch():
    result = select_relevant_memories(
        request(),
        search_result([memory()], mode="keyword"),
    )

    assert result["retrieval_status"] == "failed"


def test_access_denied_never_exposes_memory():
    result = select_relevant_memories(
        request(),
        search_result(
            [memory()],
            status="access_denied",
        ),
    )

    assert result["retrieval_status"] == "access_denied"
    assert result["retrieved_memories"] == []


def test_input_not_mutated():
    items = [memory()]
    original = deepcopy(items)

    select(items)

    assert items == original
