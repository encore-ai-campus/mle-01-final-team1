from datetime import datetime, timezone
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.memory.consultation_memory_executor import (
    execute_consultation_memory,
)
from tests.test_memory_candidate_adapter import (
    consultation,
    response,
)


NOW = datetime(
    2026, 12, 16,
    tzinfo=timezone.utc,
)

MEMORY_ID = str(uuid4())


def recording(status="saved", receipt="inserted"):
    return {
        "status": status,
        "saved_memories": [{
            "memory_type": "consultation_summary",
            "status": receipt,
            "memory_id": MEMORY_ID,
        }],
    }


@pytest.fixture
def agent():
    service = MagicMock()

    service.record_memory.return_value = recording()

    service.process_embeddings.return_value = {
        "status": "completed",
        "results": [{
            "memory_id": MEMORY_ID,
            "status": "saved",
        }],
    }

    return service


def execute(agent, result=None, public=None, **kwargs):
    return execute_consultation_memory(
        agent,
        consultation() if result is None else result,
        response() if public is None else public,
        **{
            "event_at": NOW,
            **kwargs,
        },
    )


def test_successful_execution(agent):
    result = execute(agent)

    assert result["status"] == "saved"

    agent.record_memory.assert_called_once()
    agent.process_embeddings.assert_called_once()


def test_recording_arguments(agent):
    execute(agent)

    args = agent.record_memory.call_args

    assert args.args[0]["operation"] == "record_memory"
    assert args.kwargs["consultation_kind"] == "recommendation"
    assert args.kwargs["consultation_purpose"] == "적금 추천"
    assert args.kwargs["is_hypothetical"] is False
    assert args.kwargs["event_at"] == NOW


def test_embedding_receives_recording_result(agent):
    execute(agent)

    agent.process_embeddings.assert_called_once_with(
        agent.record_memory.return_value
    )


def test_missing_candidates(agent):
    result = consultation()
    result["memory_candidates"] = []

    assert execute(agent, result)["status"] == "skipped"

    agent.record_memory.assert_not_called()
    agent.process_embeddings.assert_not_called()


def test_hypothetical_consultation(agent):
    result = consultation()
    result["memory_candidates"][0]["is_hypothetical"] = True

    assert execute(agent, result)["status"] == "skipped"

    agent.record_memory.assert_not_called()
    agent.process_embeddings.assert_not_called()


@pytest.mark.parametrize("status", [
    "failed",
    "skipped",
    "access_denied",
])
def test_recording_not_completed(agent, status):
    agent.record_memory.return_value = {
        "status": status,
        "saved_memories": [],
    }

    result = execute(agent)

    assert result["status"] == status

    agent.process_embeddings.assert_not_called()


def test_recording_exception(agent):
    agent.record_memory.side_effect = RuntimeError(
        "Database unavailable"
    )

    assert execute(agent)["status"] == "failed"

    agent.process_embeddings.assert_not_called()


def test_invalid_recording_result(agent):
    agent.record_memory.return_value = {}

    assert execute(agent)["status"] == "failed"

    agent.process_embeddings.assert_not_called()


def test_duplicate_recording(agent):
    agent.record_memory.return_value = recording(
        status="duplicate",
        receipt="duplicate",
    )

    result = execute(agent)

    assert result["status"] == "duplicate"

    agent.process_embeddings.assert_called_once()


@pytest.mark.parametrize("status", [
    "failed",
    "partial",
    "skipped",
])
def test_embedding_not_completed(agent, status):
    agent.process_embeddings.return_value = {
        "status": status,
        "results": [],
    }

    result = execute(agent)

    assert result["status"] == "partial"
    assert result["recording"]["status"] == "saved"


def test_embedding_exception(agent):
    agent.process_embeddings.side_effect = RuntimeError(
        "Embedding unavailable"
    )

    result = execute(agent)

    assert result["status"] == "partial"
    assert result["recording"]["status"] == "saved"
    assert result["embedding"]["status"] == "failed"


def test_embedding_access_denied(agent):
    agent.process_embeddings.return_value = {
        "status": "access_denied",
        "results": [],
    }

    result = execute(agent)

    assert result["status"] == "access_denied"
    assert result["recording"] is None


def test_invalid_embedding_result(agent):
    agent.process_embeddings.return_value = None

    result = execute(agent)

    assert result["status"] == "partial"
    assert result["recording"]["status"] == "saved"


@pytest.mark.parametrize("event_at", [
    None,
    "2026-12-16",
    datetime(2026, 12, 16),
])
def test_invalid_event_timestamp(agent, event_at):
    result = execute(
        agent,
        event_at=event_at,
    )

    assert result["status"] == "failed"

    agent.record_memory.assert_not_called()
    agent.process_embeddings.assert_not_called()


def test_execution_order(agent):
    execute(agent)

    names = [
        call[0]
        for call in agent.mock_calls
    ]

    assert names == [
        "record_memory",
        "process_embeddings",
    ]
