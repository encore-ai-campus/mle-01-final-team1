from datetime import date, datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from agent.profile.unified_profile_agent import (
    UnifiedProfileAgent,
)


OWNER = uuid4()
AS_OF = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def context_request():
    return {
        "operation": "prepare_context",
        "consultation_purpose": "저축 상담",
        "information_requests": [],
        "memory_policy": "none",
    }


def record_request():
    return {
        "operation": "record_memory",
        "event_id": "event_01",
        "consultation_id": "consultation_01",
        "turn_id": "turn_01",
        "event_type": "consultation_completed",
        "response_status": "completed",
        "final_advice": {
            "advice_id": "advice_01",
            "validation": "passed",
            "summary": "저축 상담 결과",
        },
    }


@pytest.fixture
def persistence():
    service = MagicMock()
    service.user_id = OWNER
    return service


@pytest.fixture
def agent(persistence):
    return UnifiedProfileAgent(
        authenticated_user_id=OWNER,
        persistence_service=persistence,
        memory_service=MagicMock(),
        classification_model=MagicMock(),
        fallback_model=MagicMock(),
        embedding_service=MagicMock(),
    )


def prepare(agent, request=None):
    return agent.prepare_context(
        context_request() if request is None else request,
        user_text="적금 추천해 주세요.",
        turn_id="turn_01",
        consultation_id="consultation_01",
        as_of=AS_OF,
    )


def record(agent, request=None):
    return agent.record_memory(
        record_request() if request is None else request,
        consultation_kind="recommendation",
        consultation_purpose="적금 추천",
        is_hypothetical=False,
        event_at=NOW,
        response={},
    )


def test_authenticated_owner(agent):
    assert agent.user_id == OWNER


def test_invalid_owner_type(persistence):
    with pytest.raises(ValueError):
        UnifiedProfileAgent(
            authenticated_user_id=str(OWNER),
            persistence_service=persistence,
            memory_service=MagicMock(),
            classification_model=MagicMock(),
        )


def test_owner_mismatch(persistence):
    with pytest.raises(ValueError):
        UnifiedProfileAgent(
            authenticated_user_id=uuid4(),
            persistence_service=persistence,
            memory_service=MagicMock(),
            classification_model=MagicMock(),
        )


def test_prepare_context_delegation(agent):
    expected = {"status": "ready"}

    with patch(
        "agent.profile.unified_profile_agent.run_prepare_context",
        return_value=expected,
    ) as execute:
        result = prepare(agent)

    assert result == expected
    execute.assert_called_once()


def test_prepare_context_owner_forwarded(agent):
    with patch(
        "agent.profile.unified_profile_agent.run_prepare_context",
    ) as execute:
        prepare(agent)

    assert execute.call_args.kwargs[
        "authenticated_user_id"
    ] == OWNER


def test_prepare_context_services_forwarded(agent):
    with patch(
        "agent.profile.unified_profile_agent.run_prepare_context",
    ) as execute:
        prepare(agent)

    args = execute.call_args.kwargs

    assert args["persistence_service"] is agent.persistence_service
    assert args["memory_service"] is agent.memory_service
    assert args["classification_model"] is agent.classification_model
    assert args["fallback_model"] is agent.fallback_model
    assert args["embedding_service"] is agent.embedding_service


def test_invalid_context_request(agent):
    with patch(
        "agent.profile.unified_profile_agent.run_prepare_context",
    ) as execute:
        with pytest.raises(ValueError):
            prepare(agent, {})

    execute.assert_not_called()


def test_record_memory_delegation(agent):
    expected = {
        "status": "saved",
        "saved_memories": [],
    }

    with patch(
        "agent.profile.unified_profile_agent.record_consultation_memory",
        return_value=expected,
    ) as execute:
        result = record(agent)

    assert result == expected
    execute.assert_called_once()


def test_record_memory_owner_forwarded(agent):
    with patch(
        "agent.profile.unified_profile_agent.record_consultation_memory",
    ) as execute:
        record(agent)

    assert execute.call_args.kwargs[
        "authenticated_user_id"
    ] == str(OWNER)


def test_record_does_not_embed(agent):
    with patch(
        "agent.profile.unified_profile_agent.record_consultation_memory",
    ), patch(
        "agent.profile.unified_profile_agent.process_memory_embeddings",
    ) as embed:
        record(agent)

    embed.assert_not_called()


def test_invalid_record_request(agent):
    with patch(
        "agent.profile.unified_profile_agent.record_consultation_memory",
    ) as execute:
        with pytest.raises(ValueError):
            record(agent, {})

    execute.assert_not_called()


def test_process_embeddings_delegation(agent):
    receipt = {
        "status": "skipped",
        "saved_memories": [],
    }

    with patch(
        "agent.profile.unified_profile_agent.process_memory_embeddings",
        return_value={"status": "skipped", "results": []},
    ) as execute:
        result = agent.process_embeddings(receipt)

    assert result["status"] == "skipped"

    execute.assert_called_once_with(
        agent.memory_service,
        receipt,
        authenticated_user_id=str(OWNER),
        embedding_service=agent.embedding_service,
    )
