from uuid import UUID

from agent.profile.unified_profile_agent import (
    UnifiedProfileAgent,
)
from agent.profile.profile_persistence_service import (
    ProfilePersistenceService,
)
from agent.profile.context_classification_api import (
    OpenAIContextClassifier,
)
from agent.profile.fallback_extraction_api import (
    OpenAIFallbackExtractor,
)
from agent.profile.scoped_extraction import (
    OpenAIScopedExtractor,
)
from agent.memory.postgres_memory_service import (
    PostgresMemoryService,
)
from agent.memory.memory_embedding import (
    MemoryEmbeddingService,
)


def create_unified_profile_agent(
    *,
    authenticated_user_id,
    enable_fallback=True,
    codebook=None,
):
    """Create an authenticated, request-local unified agent."""

    if not isinstance(authenticated_user_id, UUID):
        raise ValueError("Authenticated user UUID required")

    if type(enable_fallback) is not bool:
        raise ValueError("Invalid fallback setting")

    persistence_service = ProfilePersistenceService(
        authenticated_user_id
    )

    memory_service = PostgresMemoryService()

    classification_model = (
        OpenAIContextClassifier.from_env()
    )

    fallback_model = (
        OpenAIFallbackExtractor.from_env()
        if enable_fallback
        else None
    )

    scoped_model = (
        OpenAIScopedExtractor.from_env()
        if enable_fallback
        else None
    )

    embedding_service = MemoryEmbeddingService()

    return UnifiedProfileAgent(
        authenticated_user_id=authenticated_user_id,
        persistence_service=persistence_service,
        memory_service=memory_service,
        classification_model=classification_model,
        fallback_model=fallback_model,
        scoped_model=scoped_model,
        embedding_service=embedding_service,
        codebook=codebook,
    )
