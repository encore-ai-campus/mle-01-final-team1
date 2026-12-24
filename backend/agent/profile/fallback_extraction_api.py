import json
import os

from pathlib import Path
from typing import Any
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from agent.graph.transport_retry import run_transport

from agent.graph.execution_policy import (
    BudgetExceeded,
    current_budget,
    model_open,
    env_int,
    apply_reasoning,
)

from agent.profile.fallback_extraction_contracts import (
    FallbackExtractionRequest,
    FallbackExtractionResponse,
)

from agent.profile.fallback_extraction_validation import (
    ALLOWED_FALLBACK_FIELDS,
    validate_fallback_request,
    validate_fallback_response,
    validate_fallback_field,
)

from agent.profile.fallback_extraction_prompt import (
    SYSTEM_PROMPT,
)


class FallbackAPIError(RuntimeError):
    """Fallback extraction API error."""


def fallback_schema(allowed_fields=None) -> dict[str, Any]:
    """Structured response schema for supplemental extraction."""

    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["candidates"],
        "properties": {
            "candidates": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "field",
                        "raw_value",
                        "quote",
                    ],
                    "properties": {
                        "field": {
                            "type": "string",
                            "enum": sorted(
                                ALLOWED_FALLBACK_FIELDS if allowed_fields is None
                                else {validate_fallback_field(field) for field in allowed_fields}
                            ),
                        },
                        "raw_value": {
                            "anyOf": [
                                {"type": "string"},
                                {"type": "integer"},
                                {"type": "boolean"},
                            ],
                        },
                        "quote": {
                            "type": "string",
                        },
                    },
                },
            },
        },
    }


class OpenAIFallbackExtractor:
    """Budgeted structured extraction client.

    Subclasses replace only the task contract below; transport, budget and
    response handling stay shared.
    """

    role = "profile_fallback"
    note_prefix = "PROFILE_FALLBACK"
    instructions = SYSTEM_PROMPT
    tool_name = "extract_missing_candidates"
    tool_description = (
        "Extract missing information candidates "
        "from the user message."
    )

    def schema(self, request) -> dict[str, Any]:
        return fallback_schema(request['allowed_fields'])

    def validate_request(self, request) -> None:
        validate_fallback_request(request)

    def validate_response(self, response, request) -> None:
        validate_fallback_response(response, request=request)

    def skipped_response(self, request) -> dict[str, Any] | None:
        """Return the empty result when no model call is needed."""
        return None if request["allowed_fields"] else {"candidates": []}

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout: float = 15,
    ):
        if not api_key.strip() or not model.strip():
            raise ValueError(
                "OPENAI_API_KEY and model are required."
            )

        if timeout <= 0:
            raise ValueError("INVALID_TIMEOUT")

        self._api_key = api_key.strip()
        self.model = model.strip()
        self.timeout = timeout

        self.calls = 0
        self.usage: list[dict[str, int]] = []

    @classmethod
    def from_env(cls):
        from dotenv import load_dotenv

        backend = Path(__file__).resolve().parents[2]

        load_dotenv(
            backend / ".env",
            override=False,
        )

        return cls(
            api_key=os.getenv("OPENAI_API_KEY", ""),
            model=(
                os.getenv("PROFILE_FALLBACK_MODEL")
                or os.getenv("OPENAI_MODEL", "")
            ),
            timeout=env_int(
                "PROFILE_FALLBACK_TIMEOUT_SECONDS",
                15,
                1,
                120,
            ),
        )

    def __call__(
        self,
        request: FallbackExtractionRequest,
    ) -> FallbackExtractionResponse:

        self.validate_request(request)

        skipped = self.skipped_response(request)

        if skipped is not None:
            return skipped

        budget = current_budget()

        if budget is None:
            raise FallbackAPIError(
                "FALLBACK_BUDGET_REQUIRED"
            )

        if not budget.can_work(
            min_seconds=1,
            min_calls=1,
        ):
            budget.note(
                self.note_prefix + "_BUDGET_UNAVAILABLE"
            )

            raise FallbackAPIError(
                "FALLBACK_BUDGET_UNAVAILABLE"
            )

        payload = {
            "model": self.model,
            "instructions": self.instructions,
            "input": json.dumps(
                request,
                ensure_ascii=False,
                allow_nan=False,
                separators=(',', ':'),
            ),
            "tools": [
                {
                    "type": "function",
                    "name": self.tool_name,
                    "description": self.tool_description,
                    "parameters": self.schema(request),
                    "strict": True,
                },
            ],
            "tool_choice": {
                "type": "function",
                "name": self.tool_name,
            },
            "parallel_tool_calls": False,
            "store": False,
            "max_output_tokens": env_int(
                "PROFILE_FALLBACK_MAX_OUTPUT_TOKENS",
                2000,
                100,
                12000,
            ),
        }

        apply_reasoning(
            payload,
            "PROFILE_FALLBACK",
        )

        http_request = Request(
            "https://api.openai.com/v1/responses",
            data=json.dumps(
                payload,
                ensure_ascii=False,
                allow_nan=False,
                separators=(',', ':'),
            ).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )

        def read():
            with model_open(
                http_request,
                timeout=self.timeout,
                role=self.role,
                opener=urlopen,
            ) as response:
                self.calls += 1
                return json.loads(response.read().decode("utf-8"))

        try:
            raw = run_transport(read, role=self.role, budget=budget)

        except BudgetExceeded:
            budget.note(
                self.note_prefix + "_BUDGET_EXCEEDED"
            )

            raise FallbackAPIError(
                "FALLBACK_BUDGET_EXCEEDED"
            ) from None

        except HTTPError as exc:
            budget.note(
                self.note_prefix + "_HTTP_ERROR",
                status_code=exc.code,
            )

            raise FallbackAPIError(
                f"FALLBACK_HTTP_{exc.code}"
            ) from None

        except (
            URLError,
            TimeoutError,
            OSError,
            HTTPException,
            ValueError,
        ):
            budget.note(
                self.note_prefix + "_API_ERROR"
            )

            raise FallbackAPIError(
                "FALLBACK_API_ERROR"
            ) from None

        if not isinstance(raw, dict):
            raise FallbackAPIError(
                "FALLBACK_INVALID_RESPONSE"
            )

        usage = raw.get("usage")

        if isinstance(usage, dict):
            self.usage.append({
                key: usage[key]
                for key in (
                    "input_tokens",
                    "output_tokens",
                    "total_tokens",
                )
                if (
                    type(usage.get(key)) is int
                    and usage[key] >= 0
                )
            })

        if raw.get("status") != "completed":
            raise FallbackAPIError(
                "FALLBACK_RESPONSE_INCOMPLETE"
            )

        output = raw.get("output")

        if not isinstance(output, list):
            raise FallbackAPIError(
                "FALLBACK_INVALID_OUTPUT"
            )

        calls = [
            item
            for item in output
            if isinstance(item, dict)
            and item.get("type") == "function_call"
        ]

        if (
            len(calls) != 1
            or calls[0].get("name")
            != self.tool_name
        ):
            raise FallbackAPIError(
                "FALLBACK_INVALID_FUNCTION_CALL"
            )

        try:
            result = json.loads(
                calls[0]["arguments"]
            )

            self.validate_response(result, request)

        except (KeyError, TypeError, ValueError):
            raise FallbackAPIError(
                "FALLBACK_INVALID_RESPONSE"
            ) from None

        return result
