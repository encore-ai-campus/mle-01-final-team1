from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agent.memory.memory_embedding import (
    MemoryEmbeddingService,
    validate_embedding,
    EMBEDDING_MODEL,
    DIMENSIONS,
)


def valid_vector():
    return [0.1] * DIMENSIONS


def fake_client(vector=None):
    client = MagicMock()

    client.embeddings.create.return_value = SimpleNamespace(
        model=EMBEDDING_MODEL,
        data=[
            SimpleNamespace(
                embedding=(
                    valid_vector()
                    if vector is None
                    else vector
                )
            )
        ],
    )

    return client


def test_valid_embedding():
    vector = validate_embedding(valid_vector())

    assert len(vector) == 1536
    assert all(type(value) is float for value in vector)


@pytest.mark.parametrize("vector", [
    None,
    {},
    [],
    [0.1] * 1535,
    [0.1] * 1537,
    [0.0] * 1536,
    ["0.1"] * 1536,
    [True] * 1536,
    [float("nan")] * 1536,
    [float("inf")] * 1536,
    [float("-inf")] * 1536,
])
def test_invalid_embedding(vector):
    with pytest.raises(ValueError):
        validate_embedding(vector)


def test_embedding_success():
    client = fake_client()
    service = MemoryEmbeddingService(client)

    result = service.embed("적금 추천 상담 결과")

    assert result["status"] == "completed"
    assert result["model"] == EMBEDDING_MODEL
    assert result["dimensions"] == 1536
    assert len(result["embedding"]) == 1536


def test_embedding_api_arguments():
    client = fake_client()
    service = MemoryEmbeddingService(client)

    service.embed("  적금 상담  ")

    client.embeddings.create.assert_called_once_with(
        model="text-embedding-3-small",
        input="적금 상담",
        dimensions=1536,
        encoding_format="float",
    )


@pytest.mark.parametrize("content", [
    None,
    "",
    "   ",
    123,
    [],
    "a" * 4001,
])
def test_invalid_content(content):
    client = fake_client()
    service = MemoryEmbeddingService(client)

    result = service.embed(content)

    assert result["status"] == "failed"
    assert result["reason"] == "invalid_content"

    client.embeddings.create.assert_not_called()


def test_api_failure():
    client = fake_client()
    client.embeddings.create.side_effect = RuntimeError()

    service = MemoryEmbeddingService(client)

    result = service.embed("상담 결과")

    assert result["status"] == "failed"
    assert result["reason"] == "embedding_failed"
    assert "embedding" not in result


def test_invalid_api_vector():
    client = fake_client([0.1] * 100)
    service = MemoryEmbeddingService(client)

    result = service.embed("상담 결과")

    assert result["status"] == "failed"


def test_unexpected_model():
    client = fake_client()

    client.embeddings.create.return_value.model = "other-model"

    service = MemoryEmbeddingService(client)

    assert service.embed("상담 결과")["status"] == "failed"


def test_empty_api_response():
    client = fake_client()

    client.embeddings.create.return_value.data = []

    service = MemoryEmbeddingService(client)

    assert service.embed("상담 결과")["status"] == "failed"


def test_multiple_api_results():
    client = fake_client()

    response = client.embeddings.create.return_value
    response.data = response.data * 2

    service = MemoryEmbeddingService(client)

    assert service.embed("상담 결과")["status"] == "failed"


def test_no_api_call_on_initialization():
    client = fake_client()

    MemoryEmbeddingService(client)

    client.embeddings.create.assert_not_called()


from agent.memory.memory_embedding import (
    prepare_embedding_text,
    MAX_INPUT_LENGTH,
)


def test_prepare_short_embedding_text():
    content = "월 50만원씩 저축하는 상담"

    assert prepare_embedding_text(content) == content


def test_prepare_embedding_boundary():
    content = "a" * MAX_INPUT_LENGTH

    assert prepare_embedding_text(content) == content


def test_prepare_long_embedding_text():
    content = "a" * 32000

    result = prepare_embedding_text(content)

    assert len(result) == MAX_INPUT_LENGTH
    assert len(content) == 32000


def test_prepare_preserves_consultation_purpose():
    content = (
        "상담 목적: 목돈 마련\n"
        "상담 결과: 적금 추천\n"
        + "추가 설명\n" * 2000
    )

    result = prepare_embedding_text(content)

    assert "상담 목적: 목돈 마련" in result
    assert "상담 결과: 적금 추천" in result
    assert len(result) <= MAX_INPUT_LENGTH


def test_prepare_embedding_whitespace():
    assert prepare_embedding_text(" 적금 상담 ") == "적금 상담"


@pytest.mark.parametrize("content", [
    None,
    "",
    "   ",
    123,
    "invalid\x00content",
])
def test_prepare_invalid_embedding_content(content):
    with pytest.raises(ValueError):
        prepare_embedding_text(content)
