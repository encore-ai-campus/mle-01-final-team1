from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.memory.memory_retrieval import (
    retrieve_consultation_memory,
)
from agent.memory.memory_record_policy import MEMORY_ORIGIN
from agent.profile.result_validation import (
    validate_memory_context_result,
)


OWNER = str(uuid4())


def memory(score=0.8):
    return {
        "memory_id": "memory_01",
        "memory_type": "consultation_summary",
        "consultation_id": "consultation_01",
        "event_id": "event_01",
        "content": "적금과 목돈 마련 상담",
        "source_ref": "advice_01",
        "target_ref": None,
        "metadata": {"origin": MEMORY_ORIGIN},
        "created_at": "2026-12-15T00:00:00+00:00",
        "event_at": "2026-12-15T00:00:00+00:00",
        "similarity_score": score,
    }


@pytest.fixture
def service():
    service = MagicMock()

    def search(request, **kwargs):
        item = memory()

        if request["search_mode"] not in {
            "semantic", "hybrid"
        }:
            item.pop("similarity_score")

        return {
            "retrieval_status": "found",
            "retrieved": [item],
            "search_mode": request["search_mode"],
        }

    service.search_consultation_memories.side_effect = search

    return service


def retrieve(service, **kwargs):
    return retrieve_consultation_memory(
        service,
        **{
            "authenticated_user_id": OWNER,
            "memory_policy": "if_relevant",
            "memory_purpose": "이전 저축 상담 확인",
            **kwargs,
        }
    )


def test_memory_not_requested(service):
    result = retrieve(
        service,
        memory_policy="none",
    )

    assert result["retrieval_status"] == "not_requested"
    assert result["retrieved_memories"] == []

    service.search_consultation_memories.assert_not_called()


@pytest.mark.parametrize("owner", [
    None,
    "",
    "invalid",
])
def test_invalid_owner(service, owner):
    result = retrieve(
        service,
        authenticated_user_id=owner,
    )

    assert result["retrieval_status"] == "access_denied"

    service.search_consultation_memories.assert_not_called()


@pytest.mark.parametrize("options,mode", [
    ({"latest": True}, "metadata"),
    ({"consultation_id": "consultation_01"}, "metadata"),
    ({"event_id": "event_01"}, "metadata"),
    ({"exact_keyword": "적금"}, "keyword"),
    ({"query": "목돈 마련"}, "semantic"),
    ({
        "query": "목돈 마련",
        "memory_types": ["consultation_summary"],
    }, "hybrid"),
])
def test_search_mode_integration(service, options, mode):
    result = retrieve(service, **options)

    assert result["retrieval_status"] == "found"

    service.search_consultation_memories.assert_called_once()

    args = service.search_consultation_memories.call_args

    assert args.args[0]["search_mode"] == mode
    assert args.kwargs["authenticated_user_id"] == OWNER

    validate_memory_context_result(result)


def test_embedding_service_forwarded(service):
    embedding = MagicMock()

    retrieve(
        service,
        query="목돈 마련",
        embedding_service=embedding,
    )

    args = service.search_consultation_memories.call_args

    assert args.kwargs["embedding_service"] is embedding


def test_invalid_request(service):
    result = retrieve(service, limit=100)

    assert result["retrieval_status"] == "failed"

    service.search_consultation_memories.assert_not_called()


def test_invalid_policy(service):
    result = retrieve(
        service,
        memory_policy="unknown",
    )

    assert result["retrieval_status"] == "failed"

    service.search_consultation_memories.assert_not_called()


def test_search_exception(service):
    service.search_consultation_memories.side_effect = (
        RuntimeError()
    )

    result = retrieve(service)

    assert result["retrieval_status"] == "failed"
    assert result["retrieved_memories"] == []


@pytest.mark.parametrize("status", [
    "failed",
    "no_match",
    "access_denied",
])
def test_search_status_preserved(service, status):
    service.search_consultation_memories.side_effect = None

    service.search_consultation_memories.return_value = {
        "retrieval_status": status,
        "retrieved": [],
        "search_mode": "semantic",
    }

    result = retrieve(service)

    assert result["retrieval_status"] == status
    assert result["retrieved_memories"] == []

    validate_memory_context_result(result)


def test_low_similarity_filtered(service):
    service.search_consultation_memories.side_effect = None

    service.search_consultation_memories.return_value = {
        "retrieval_status": "found",
        "retrieved": [memory(score=0.2)],
        "search_mode": "semantic",
    }

    result = retrieve(service)

    assert result["retrieval_status"] == "no_match"
    assert result["retrieved_memories"] == []


def test_required_memory(service):
    result = retrieve(
        service,
        memory_policy="required",
    )

    assert result["retrieval_status"] == "found"

    validate_memory_context_result(result)


def test_context_contract(service):
    result = retrieve(service)

    assert set(result) == {
        "retrieval_status",
        "retrieved_memories",
    }

    item = result["retrieved_memories"][0]

    assert item["similarity_score"] == 0.8
    assert item["metadata"]["event_id"] == "event_01"

    validate_memory_context_result(result)
