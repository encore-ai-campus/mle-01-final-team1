from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from agent.memory.consultation_memory_service import (
    ConsultationMemoryService,
)


OWNER = uuid4()
MODULE = "agent.memory.consultation_memory_service"


@pytest.fixture
def service():
    return ConsultationMemoryService(
        authenticated_user_id=OWNER,
        memory_service=MagicMock(),
        embedding_service=MagicMock(),
    )


def test_authenticated_owner(service):
    assert service.user_id == OWNER


def test_invalid_owner():
    with pytest.raises(ValueError):
        ConsultationMemoryService(
            authenticated_user_id=str(OWNER),
            memory_service=MagicMock(),
        )


def test_recording_forwarded(service):
    request = {"operation": "record_memory"}
    now = datetime.now(timezone.utc)

    with patch(
        MODULE + ".record_consultation_memory"
    ) as record:

        service.record_memory(
            request,
            event_at=now,
        )

        record.assert_called_once_with(
            service.memory_service,
            request,
            authenticated_user_id=str(OWNER),
            event_at=now,
        )


def test_embedding_forwarded(service):
    result = {
        "status": "saved",
        "saved_memories": [],
    }

    with patch(
        MODULE + ".process_memory_embeddings"
    ) as embed:

        service.process_embeddings(result)

        embed.assert_called_once_with(
            service.memory_service,
            result,
            authenticated_user_id=str(OWNER),
            embedding_service=service.embedding_service,
        )


def test_owner_injection_rejected(service):
    with pytest.raises(TypeError):
        service.record_memory(
            {},
            authenticated_user_id=str(uuid4()),
        )
