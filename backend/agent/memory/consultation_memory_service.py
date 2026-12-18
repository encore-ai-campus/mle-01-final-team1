from uuid import UUID

from agent.memory.memory_recording import (
    record_consultation_memory,
    process_memory_embeddings,
)


class ConsultationMemoryService:
    """Authenticated memory-only execution service."""

    def __init__(
        self,
        *,
        authenticated_user_id,
        memory_service,
        embedding_service=None,
    ):
        if not isinstance(authenticated_user_id, UUID):
            raise ValueError("Authenticated user UUID required")

        self.user_id = authenticated_user_id
        self.memory_service = memory_service
        self.embedding_service = embedding_service

    def record_memory(self, request, **kwargs):
        return record_consultation_memory(
            self.memory_service,
            request,
            authenticated_user_id=str(self.user_id),
            **kwargs,
        )

    def process_embeddings(self, record_result):
        return process_memory_embeddings(
            self.memory_service,
            record_result,
            authenticated_user_id=str(self.user_id),
            embedding_service=self.embedding_service,
        )


def create_consultation_memory_service(
    *,
    authenticated_user_id,
):
    if not isinstance(authenticated_user_id, UUID):
        raise ValueError("Authenticated user UUID required")

    from agent.memory.postgres_memory_service import (
        PostgresMemoryService,
    )
    from agent.memory.memory_embedding import (
        MemoryEmbeddingService,
    )

    return ConsultationMemoryService(
        authenticated_user_id=authenticated_user_id,
        memory_service=PostgresMemoryService(),
        embedding_service=MemoryEmbeddingService(),
    )


def persist_completed_consultation(
    result,
    response,
    *,
    authenticated_user_id,
    event_at,
):
    """Persist eligible memories without affecting consultation delivery."""

    from agent.memory.consultation_record_adapter import (
        build_record_from_memory_candidates,
    )
    from agent.memory.consultation_memory_executor import (
        execute_consultation_memory,
    )

    try:
        if not isinstance(authenticated_user_id, UUID):
            return {"status": "access_denied"}

        data = build_record_from_memory_candidates(
            result,
            response,
        )

        if data is None:
            return {"status": "skipped"}

        service = create_consultation_memory_service(
            authenticated_user_id=authenticated_user_id,
        )

        return execute_consultation_memory(
            service,
            result,
            response,
            event_at=event_at,
        )

    except Exception:
        return {"status": "failed"}
