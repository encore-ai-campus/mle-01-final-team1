from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.memory.memory_search_validation import (
    validate_memory_search_request,
)
from agent.memory.memory_search_planner import (
    build_memory_search_request,
)
from agent.memory.postgres_memory_search import (
    _build_filters,
)
from agent.memory.memory_relevance import (
    _is_relevant,
)
from agent.memory.memory_record_policy import (
    MEMORY_ORIGIN,
)
from agent.memory.memory_retrieval import (
    retrieve_consultation_memory,
)


OWNER = str(uuid4())


def recommendation_request(category="savings"):
    return {
        "purpose": "이전 추천 확인",
        "search_mode": "metadata",
        "memory_types": ["recommendation"],
        "recommendation_category": category,
    }


def decision_request(decision="rejected"):
    return {
        "purpose": "이전 결정 확인",
        "search_mode": "metadata",
        "memory_types": ["user_decision"],
        "decision": decision,
    }


@pytest.mark.parametrize("category", [
    "savings",
    "deposit",
    "loan",
    "youth_policy",
])
def test_valid_category(category):
    result = validate_memory_search_request(
        recommendation_request(category)
    )

    assert result["recommendation_category"] == category


def test_invalid_category():
    with pytest.raises(ValueError):
        validate_memory_search_request(
            recommendation_request("unknown")
        )


@pytest.mark.parametrize("decision", [
    "accepted",
    "rejected",
    "deferred",
    "enrolled",
])
def test_valid_decision(decision):
    result = validate_memory_search_request(
        decision_request(decision)
    )

    assert result["decision"] == decision


def test_invalid_decision():
    with pytest.raises(ValueError):
        validate_memory_search_request(
            decision_request("unknown")
        )


def test_category_requires_recommendation_type():
    req = recommendation_request()
    req["memory_types"] = ["consultation_summary"]

    with pytest.raises(ValueError):
        validate_memory_search_request(req)


def test_decision_requires_decision_type():
    req = decision_request()
    req["memory_types"] = ["recommendation"]

    with pytest.raises(ValueError):
        validate_memory_search_request(req)


def test_category_metadata_search():
    result = build_memory_search_request(
        memory_policy="required",
        memory_purpose="이전 적금 확인",
        memory_types=["recommendation"],
        recommendation_category="savings",
    )

    assert result["search_mode"] == "metadata"
    assert "query" not in result


def test_decision_metadata_search():
    result = build_memory_search_request(
        memory_policy="required",
        memory_purpose="이전 거절 결정 확인",
        memory_types=["user_decision"],
        decision="rejected",
    )

    assert result["search_mode"] == "metadata"
    assert result["decision"] == "rejected"


def test_category_sql_filter():
    req = validate_memory_search_request(
        recommendation_request()
    )

    conditions, params = _build_filters(req, OWNER)

    assert (
        "metadata->'recommendations' @> %s::jsonb"
        in conditions
    )

    assert params[-1].obj == [{
        "category": "savings",
        "agent": "product",
    }]


def test_decision_sql_filter():
    req = validate_memory_search_request(
        decision_request()
    )

    conditions, params = _build_filters(req, OWNER)

    assert "metadata->>'decision' = %s" in conditions
    assert params[-1] == "rejected"


def recommendation(category="savings"):
    return {
        "memory_type": "recommendation",
        "metadata": {
            "origin": MEMORY_ORIGIN,
            "recommendations": [{
                "category": category,
                "agent": "product",
            }],
        },
    }


def test_matching_category_relevant():
    req = validate_memory_search_request(
        recommendation_request()
    )

    assert _is_relevant(
        recommendation(), req, 0.5
    )


def test_other_category_not_relevant():
    req = validate_memory_search_request(
        recommendation_request()
    )

    assert not _is_relevant(
        recommendation("deposit"), req, 0.5
    )


def test_matching_decision_relevant():
    req = validate_memory_search_request(
        decision_request()
    )

    item = {
        "memory_type": "user_decision",
        "metadata": {
            "origin": MEMORY_ORIGIN,
            "decision": "rejected",
        },
    }

    assert _is_relevant(item, req, 0.5)


def test_other_decision_not_relevant():
    req = validate_memory_search_request(
        decision_request()
    )

    item = {
        "memory_type": "user_decision",
        "metadata": {
            "origin": MEMORY_ORIGIN,
            "decision": "accepted",
        },
    }

    assert not _is_relevant(item, req, 0.5)


def test_retrieval_forwards_category():
    service = MagicMock()

    service.search_consultation_memories.return_value = {
        "retrieval_status": "no_match",
        "search_mode": "metadata",
        "retrieved": [],
    }

    result = retrieve_consultation_memory(
        service,
        authenticated_user_id=OWNER,
        memory_policy="required",
        memory_purpose="이전 적금 확인",
        memory_types=["recommendation"],
        recommendation_category="savings",
    )

    assert result["retrieval_status"] == "no_match"

    req = service.search_consultation_memories.call_args.args[0]

    assert req["search_mode"] == "metadata"
    assert req["recommendation_category"] == "savings"
