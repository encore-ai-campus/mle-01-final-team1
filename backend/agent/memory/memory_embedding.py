import math
import os

from openai import OpenAI


EMBEDDING_MODEL = "text-embedding-3-small"
DIMENSIONS = 1536
MAX_INPUT_LENGTH = 4000


def validate_embedding(vector):
    if not isinstance(vector, list):
        raise ValueError("Invalid embedding type")

    if len(vector) != DIMENSIONS:
        raise ValueError("Invalid embedding dimensions")

    for value in vector:
        if type(value) not in (int, float):
            raise ValueError("Invalid embedding value")

        if not math.isfinite(value):
            raise ValueError("Non-finite embedding value")

    if not any(value != 0 for value in vector):
        raise ValueError("Zero embedding")

    return [float(value) for value in vector]


class MemoryEmbeddingService:

    def __init__(self, client=None):
        self._client = client

    def _get_client(self):
        if self._client is None:
            self._client = OpenAI(
                api_key=os.getenv("OPENAI_API_KEY"),
                timeout=10.0,
                max_retries=0,
            )

        return self._client

    def embed(self, content):
        if (
            not isinstance(content, str)
            or not content.strip()
            or len(content) > MAX_INPUT_LENGTH
        ):
            return {
                "status": "failed",
                "reason": "invalid_content",
            }

        try:
            response = self._get_client().embeddings.create(
                model=EMBEDDING_MODEL,
                input=content.strip(),
                dimensions=DIMENSIONS,
                encoding_format="float",
            )

            if response.model != EMBEDDING_MODEL:
                raise ValueError("Unexpected embedding model")

            if len(response.data) != 1:
                raise ValueError("Invalid embedding response")

            vector = validate_embedding(
                response.data[0].embedding
            )

            return {
                "status": "completed",
                "embedding": vector,
                "model": EMBEDDING_MODEL,
                "dimensions": DIMENSIONS,
            }

        except Exception:
            return {
                "status": "failed",
                "reason": "embedding_failed",
            }


def prepare_embedding_text(content):
    """Prepare bounded embedding input without modifying stored memory."""

    if (
        not isinstance(content, str)
        or not content.strip()
        or "\x00" in content
    ):
        raise ValueError("Invalid memory content")

    content = content.strip()

    if len(content) <= MAX_INPUT_LENGTH:
        return content

    lines = [
        line.strip()
        for line in content.splitlines()
        if line.strip()
    ]

    selected = []
    remaining = MAX_INPUT_LENGTH

    for line in lines:
        separator = 1 if selected else 0
        available = remaining - separator

        if available <= 0:
            break

        if len(line) <= available:
            selected.append(line)
            remaining -= len(line) + separator
        elif not selected:
            selected.append(line[:available])
            break

    return "\n".join(selected)
