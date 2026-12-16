from typing import Literal, TypedDict


FallbackRawValue = str | int | bool

FallbackStatus = Literal[
    "completed",
    "skipped",
    "failed",
]


class FallbackCandidate(TypedDict):
    field: str
    raw_value: FallbackRawValue
    quote: str


class FallbackExtractionRequest(TypedDict):
    user_text: str
    allowed_fields: list[str]
    existing_candidates: list[FallbackCandidate]
    unresolved_income_quotes: list[str]


class FallbackExtractionResponse(TypedDict):
    candidates: list[FallbackCandidate]


class FallbackExtractionResult(TypedDict):
    status: FallbackStatus
    candidates: list[FallbackCandidate]
