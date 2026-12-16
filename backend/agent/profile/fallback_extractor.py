from copy import deepcopy
from typing import Any, Callable

from agent.profile.extraction_contracts import (
    ExtractionResult,
)
from agent.profile.extraction_validation import (
    validate_extraction_result,
)
from agent.profile.fallback_extraction_contracts import (
    FallbackExtractionRequest,
    FallbackExtractionResult,
)
from agent.profile.fallback_extraction_validation import (
    ALLOWED_FALLBACK_FIELDS,
    INCOME_FIELDS,
    validate_fallback_field,
    validate_fallback_request,
    validate_fallback_response,
)
from agent.profile.information_fields import (
    resolve_information_field,
)


FallbackModel = Callable[
    [FallbackExtractionRequest],
    Any,
]


def build_fallback_request(
    user_text: str,
    extraction_result: ExtractionResult,
    *,
    turn_id: str,
    allowed_fields: list[str] | None = None,
) -> FallbackExtractionRequest:
    """Build a request for supplemental extraction."""

    validate_extraction_result(
        extraction_result,
        user_text=user_text,
        turn_id=turn_id,
    )

    fields = (
        sorted(ALLOWED_FALLBACK_FIELDS)
        if allowed_fields is None
        else [
            validate_fallback_field(field)
            for field in allowed_fields
        ]
    )

    unresolved_quotes = [
        item["quote"]
        for item in extraction_result.get(
            "unresolved_candidates", []
        )
    ]

    if unresolved_quotes:
        fields = [
            field for field in fields
            if field not in INCOME_FIELDS
        ]

    existing_candidates = []

    for item in extraction_result["information"]:
        field = resolve_information_field(
            item["field"]
        )["field"]

        if field not in ALLOWED_FALLBACK_FIELDS:
            continue

        existing_candidates.append({
            "field": field,
            "raw_value": deepcopy(item["raw_value"]),
            "quote": item["quote"],
        })

    request: FallbackExtractionRequest = {
        "user_text": user_text,
        "allowed_fields": fields,
        "existing_candidates": existing_candidates,
        "unresolved_income_quotes": unresolved_quotes,
    }

    validate_fallback_request(request)

    return request


def extract_fallback(
    request: FallbackExtractionRequest,
    model: FallbackModel,
) -> FallbackExtractionResult:
    """Execute supplemental extraction safely."""

    validate_fallback_request(request)

    if not request["allowed_fields"]:
        return {
            "status": "skipped",
            "candidates": [],
        }

    try:
        response = model(deepcopy(request))

        validate_fallback_response(
            response,
            request=request,
        )

        return {
            "status": "completed",
            "candidates": deepcopy(
                response["candidates"]
            ),
        }

    except Exception:
        return {
            "status": "failed",
            "candidates": [],
        }


def supplement_extracted_information(
    user_text: str,
    extraction_result: ExtractionResult,
    *,
    turn_id: str,
    model: FallbackModel,
    allowed_fields: list[str] | None = None,
) -> tuple[
    ExtractionResult,
    FallbackExtractionResult,
]:
    """Merge supplemental candidates with rule extraction."""

    request = build_fallback_request(
        user_text,
        extraction_result,
        turn_id=turn_id,
        allowed_fields=allowed_fields,
    )

    merged = deepcopy(extraction_result)

    fallback_result = extract_fallback(
        request,
        model,
    )

    if fallback_result["status"] != "completed":
        return merged, fallback_result

    for candidate in fallback_result["candidates"]:
        merged["information"].append({
            "field": validate_fallback_field(
                candidate["field"]
            ),
            "raw_value": deepcopy(
                candidate["raw_value"]
            ),
            "quote": candidate["quote"],
            "method": "llm",
            "subject": "unknown",
            "context": "unknown",
            "assertion": "unknown",
            "turn_id": turn_id,
        })

    if (
        merged["status"] == "failed"
        and fallback_result["candidates"]
    ):
        merged["status"] = "partial"
        merged["reason"] = "rule_extraction_failed"

    validate_extraction_result(
        merged,
        user_text=user_text,
        turn_id=turn_id,
    )

    return merged, fallback_result
