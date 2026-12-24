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

from agent.profile.context_classification_contracts import (
    ClassificationRequest,
    ClassificationResponse,
)

from agent.profile.context_classification_validation import (
    validate_classification_request,
    validate_classification_response,
)

from agent.profile.context_classification_prompt import (
    SYSTEM_PROMPT,
)


class ClassificationAPIError(RuntimeError):
    """문맥 판단 API 호출 오류."""


def classification_schema() -> dict[str, Any]:
    """LLM이 반환할 구조화 응답 스키마."""

    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["classifications"],
        "properties": {
            "classifications": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "candidate_id",
                        "subject",
                        "context",
                        "assertion",
                    ],
                    "properties": {
                        "candidate_id": {
                            "type": "string",
                        },
                        "subject": {
                            "type": "string",
                            "enum": [
                                "self",
                                "other",
                                "unknown",
                            ],
                        },
                        "context": {
                            "type": "string",
                            "enum": [
                                "actual",
                                "consultation",
                                "hypothetical",
                                "unknown",
                            ],
                        },
                        "assertion": {
                            "type": "string",
                            "enum": [
                                "statement",
                                "correction",
                                "negation",
                                "question",
                                "unknown",
                            ],
                        },
                    },
                },
            },
        },
    }


class OpenAIContextClassifier:

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout: float = 15,
    ):
        if not api_key.strip() or not model.strip():
            raise ValueError(
                "OPENAI_API_KEY와 모델 설정이 필요합니다."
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
                os.getenv("PROFILE_CLASSIFICATION_MODEL")
                or os.getenv("OPENAI_MODEL", "")
            ),
            timeout=env_int(
                "PROFILE_CLASSIFICATION_TIMEOUT_SECONDS",
                15,
                1,
                120,
            ),
        )

    def __call__(
        self,
        request: ClassificationRequest,
    ) -> ClassificationResponse:

        validate_classification_request(request)

        if not request["candidates"]:
            return {"classifications": []}

        budget = current_budget()

        # 상담 실행 예산 없이 실제 API를 호출하지 않는다.
        if budget is None:
            raise ClassificationAPIError(
                "CLASSIFICATION_BUDGET_REQUIRED"
            )

        if not budget.can_work(
            min_seconds=1,
            min_calls=1,
        ):
            budget.note(
                "PROFILE_CLASSIFICATION_BUDGET_UNAVAILABLE"
            )

            raise ClassificationAPIError(
                "CLASSIFICATION_BUDGET_UNAVAILABLE"
            )

        payload = {
            "model": self.model,
            "instructions": SYSTEM_PROMPT,
            "input": json.dumps(
                request,
                ensure_ascii=False,
                allow_nan=False,
                separators=(',', ':'),
            ),
            "tools": [
                {
                    "type": "function",
                    "name": "classify_candidates",
                    "description": (
                        "Classify existing information candidates."
                    ),
                    "parameters": classification_schema(),
                    "strict": True,
                },
            ],
            "tool_choice": {
                "type": "function",
                "name": "classify_candidates",
            },
            "parallel_tool_calls": False,
            "store": False,
            "max_output_tokens": env_int(
                "PROFILE_CLASSIFICATION_MAX_OUTPUT_TOKENS",
                2000,
                100,
                12000,
            ),
        }

        apply_reasoning(
            payload,
            "PROFILE_CLASSIFICATION",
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
                role="profile_classification",
                opener=urlopen,
            ) as response:
                self.calls += 1
                return json.loads(response.read().decode("utf-8"))

        try:
            raw = run_transport(read, role="profile_classification", budget=budget)

        except BudgetExceeded:
            budget.note(
                "PROFILE_CLASSIFICATION_BUDGET_EXCEEDED"
            )

            raise ClassificationAPIError(
                "CLASSIFICATION_BUDGET_EXCEEDED"
            ) from None

        except HTTPError as exc:
            budget.note(
                "PROFILE_CLASSIFICATION_HTTP_ERROR",
                status_code=exc.code,
            )

            raise ClassificationAPIError(
                f"CLASSIFICATION_HTTP_{exc.code}"
            ) from None

        except (
            URLError,
            TimeoutError,
            OSError,
            HTTPException,
            ValueError,
        ):
            budget.note(
                "PROFILE_CLASSIFICATION_API_ERROR"
            )

            raise ClassificationAPIError(
                "CLASSIFICATION_API_ERROR"
            ) from None

        if (
            not isinstance(raw, dict)
            or raw.get("status") != "completed"
        ):
            raise ClassificationAPIError(
                "CLASSIFICATION_RESPONSE_INCOMPLETE"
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
                if type(usage.get(key)) is int
            })

        output = raw.get("output")

        if not isinstance(output, list):
            raise ClassificationAPIError(
                "CLASSIFICATION_INVALID_OUTPUT"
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
            != "classify_candidates"
        ):
            raise ClassificationAPIError(
                "CLASSIFICATION_INVALID_FUNCTION_CALL"
            )

        try:
            result = json.loads(
                calls[0]["arguments"]
            )

            validate_classification_response(
                result,
                request,
            )

        except (KeyError, TypeError, ValueError):
            raise ClassificationAPIError(
                "CLASSIFICATION_INVALID_RESPONSE"
            ) from None

        return result
