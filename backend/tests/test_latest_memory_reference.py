from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.memory.memory_reference_strategy import (
    select_reference_strategy,
)
from agent.memory.memory_reference_resolver import (
    resolve_latest_reference,
)
from agent.profile.scoped_memory_adapter import (
    retrieve_scoped_memory,
)


@pytest.mark.parametrize("reference,category", [
    ("지난번 추천한 적금", "savings"),
    ("저번 추천한 예금", "deposit"),
    ("이전에 추천한 대출", "loan"),
    ("지난번 추천한 청년 정책", "youth_policy"),
])
def test_category_strategy(reference, category):
    strategy = select_reference_strategy(reference)

    assert strategy["recommendation_category"] == category
    assert strategy["latest"] is True


@pytest.mark.parametrize("reference,decision", [
    ("전에 가입하지 않기로 한 상품", "rejected"),
    ("가입하기로 한 상품", "accepted"),
    ("가입 결정을 보류한 상품", "deferred"),
])
def test_decision_strategy(reference, decision):
    strategy = select_reference_strategy(reference)

    assert strategy["decision"] == decision


@pytest.mark.parametrize("reference", [
    "청년희망적금",
    "이전에 비슷한 상담",
    "지난번 추천한 적금 말고",
    "",
])
def test_unsupported_strategy(reference):
    assert select_reference_strategy(reference) == {}


def recommendation(
    name="테스트 적금",
    category="savings",
    event_at="2026-12-15T10:00:00+00:00",
):
    return {
        "memory_id": str(uuid4()),
        "memory_type": "recommendation",
        "source_ref": "advice_" + str(uuid4()),
        "content": name,
        "metadata": {
            "event_at": event_at,
            "recommendations": [{
                "candidate_id": str(uuid4()),
                "name": name,
                "institution_name": "테스트은행",
                "category": category,
                "agent": "product",
            }],
        },
    }


def test_latest_recommendation_selected():
    strategy = select_reference_strategy(
        "지난번 추천한 적금"
    )

    result = resolve_latest_reference(
        strategy,
        [
            recommendation(
                "오래된 적금",
                event_at="2026-12-01T10:00:00+00:00",
            ),
            recommendation("최근 적금"),
        ],
    )

    assert result["reference_status"] == "resolved"
    assert "최근 적금" in result["reference_summary"]
    assert "오래된 적금" not in result["reference_summary"]


def test_wrong_category_excluded():
    strategy = select_reference_strategy(
        "지난번 추천한 적금"
    )

    result = resolve_latest_reference(
        strategy,
        [recommendation(category="deposit")],
    )

    assert result["reference_status"] == "unresolved"


def test_ambiguous_latest_timestamp():
    strategy = select_reference_strategy(
        "지난번 추천한 적금"
    )

    result = resolve_latest_reference(
        strategy,
        [
            recommendation("적금 A"),
            recommendation("적금 B"),
        ],
    )

    assert result["reference_status"] == "unresolved"


def test_missing_event_time():
    item = recommendation()
    item["metadata"].pop("event_at")

    result = resolve_latest_reference(
        select_reference_strategy("지난번 추천한 적금"),
        [item],
    )

    assert result["reference_status"] == "unresolved"


def test_latest_decision():
    item = {
        "memory_type": "user_decision",
        "source_ref": "advice_01",
        "target_ref": "product_01",
        "metadata": {
            "event_at": "2026-12-15T10:00:00+00:00",
            "decision": "rejected",
            "target_name": "테스트 적금",
        },
    }

    result = resolve_latest_reference(
        select_reference_strategy(
            "가입하지 않기로 한 상품"
        ),
        [item],
    )

    assert result["reference_status"] == "resolved"
    assert "추천 제외 조건을 의미하지 않습니다" in (
        result["reference_summary"]
    )


def test_latest_search_uses_metadata(monkeypatch):
    search = MagicMock(return_value={
        "retrieval_status": "found",
        "retrieved_memories": [recommendation()],
    })

    monkeypatch.setattr(
        "agent.profile.scoped_memory_adapter."
        "retrieve_consultation_memory",
        search,
    )

    result = retrieve_scoped_memory(
        {
            "allow_long_term_memory": True,
            "memory_scopes": [{
                "scope": "template:saving_recommendation",
                "policy": "required",
                "purpose": ["이전 추천 확인"],
                "reference": "지난번 추천한 적금",
                "allow_long_term": True,
            }],
        },
        memory_service=MagicMock(),
        authenticated_user_id=uuid4(),
    )

    args = search.call_args.kwargs

    assert args["recommendation_category"] == "savings"
    assert args["latest"] is True
    assert "query" not in args
    assert result[0]["reference_status"] == "resolved"
