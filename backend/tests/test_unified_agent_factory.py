from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.profile.unified_agent_factory import (
    create_unified_profile_agent,
)


OWNER = uuid4()

MODULE = "agent.profile.unified_agent_factory."


@pytest.fixture
def dependencies(monkeypatch):
    persistence = MagicMock()
    persistence.return_value.user_id = OWNER

    memory = MagicMock()
    classifier = MagicMock()
    fallback = MagicMock()
    scoped = MagicMock()
    embedding = MagicMock()

    mocks = {
        "ProfilePersistenceService": persistence,
        "PostgresMemoryService": memory,
        "OpenAIContextClassifier": classifier,
        "OpenAIFallbackExtractor": fallback,
        "OpenAIScopedExtractor": scoped,
        "MemoryEmbeddingService": embedding,
    }

    for name, mock in mocks.items():
        monkeypatch.setattr(MODULE + name, mock)

    return mocks


def create(**kwargs):
    return create_unified_profile_agent(**{
        "authenticated_user_id": OWNER,
        **kwargs,
    })


def test_authenticated_owner(dependencies):
    agent = create()

    assert agent.user_id == OWNER


@pytest.mark.parametrize("owner", [
    None,
    "",
    "invalid-user",
    str(OWNER),
])
def test_invalid_owner_rejected(dependencies, owner):
    with pytest.raises(ValueError):
        create(authenticated_user_id=owner)

    dependencies[
        "ProfilePersistenceService"
    ].assert_not_called()


def test_persistence_owner_binding(dependencies):
    create()

    dependencies[
        "ProfilePersistenceService"
    ].assert_called_once_with(OWNER)


def test_memory_service_binding(dependencies):
    agent = create()

    assert agent.memory_service is (
        dependencies["PostgresMemoryService"].return_value
    )


def test_classification_model_binding(dependencies):
    agent = create()

    assert agent.classification_model is (
        dependencies[
            "OpenAIContextClassifier"
        ].from_env.return_value
    )


def test_fallback_model_binding(dependencies):
    agent = create()

    assert agent.fallback_model is (
        dependencies[
            "OpenAIFallbackExtractor"
        ].from_env.return_value
    )


def test_fallback_disabled(dependencies):
    agent = create(enable_fallback=False)

    assert agent.fallback_model is None
    assert agent.scoped_model is None

    dependencies[
        "OpenAIScopedExtractor"
    ].from_env.assert_not_called()

    dependencies[
        "OpenAIFallbackExtractor"
    ].from_env.assert_not_called()


def test_invalid_fallback_setting(dependencies):
    with pytest.raises(ValueError):
        create(enable_fallback="true")


def test_embedding_service_binding(dependencies):
    agent = create()

    assert agent.embedding_service is (
        dependencies["MemoryEmbeddingService"].return_value
    )


def test_codebook_forwarded(dependencies):
    codebook = {"test": {}}

    agent = create(codebook=codebook)

    assert agent.codebook == codebook


def test_request_local_agent(dependencies):
    first = create()
    second = create()

    assert first is not second

    assert dependencies[
        "ProfilePersistenceService"
    ].call_count == 2


def test_no_model_execution_during_creation(dependencies):
    create()

    dependencies[
        "OpenAIContextClassifier"
    ].from_env.return_value.assert_not_called()

    dependencies[
        "OpenAIFallbackExtractor"
    ].from_env.return_value.assert_not_called()

    dependencies[
        "MemoryEmbeddingService"
    ].return_value.embed.assert_not_called()


def test_scoped_model_binding(dependencies):
    agent = create()

    assert agent.scoped_model is (
        dependencies[
            "OpenAIScopedExtractor"
        ].from_env.return_value
    )
