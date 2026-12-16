from agent.profile.context_classification_contracts import (
    ClassificationRequest,
    ClassificationResponse,
)
from agent.profile.contract_validation import (
    require_object,
    require_string,
    validate_keys,
)
from agent.profile.information_fields import (
    resolve_information_field,
)


SUBJECTS = {"self", "other", "unknown"}

CONTEXTS = {
    "actual",
    "consultation",
    "hypothetical",
    "unknown",
}

ASSERTIONS = {
    "statement",
    "correction",
    "negation",
    "question",
    "unknown",
}


def validate_classification_request(
    request: ClassificationRequest,
) -> None:
    """문맥 판단 요청을 검증한다."""

    require_object(request, "classification_request")

    validate_keys(
        request,
        {"user_text", "candidates"},
        set(),
        "classification_request",
    )

    require_string(request["user_text"], "user_text")

    candidates = request["candidates"]

    if not isinstance(candidates, list):
        raise ValueError("INVALID_CANDIDATES")

    seen_ids = set()

    for candidate in candidates:
        require_object(candidate, "candidate")

        validate_keys(
            candidate,
            {"candidate_id", "field", "raw_value", "quote"},
            set(),
            "candidate",
        )

        candidate_id = candidate["candidate_id"]

        require_string(candidate_id, "candidate_id")
        require_string(candidate["field"], "field")
        require_string(candidate["quote"], "quote")

        resolve_information_field(candidate["field"])

        if candidate_id in seen_ids:
            raise ValueError("DUPLICATE_CANDIDATE_ID")

        seen_ids.add(candidate_id)

        if candidate["quote"] not in request["user_text"]:
            raise ValueError("INVALID_CANDIDATE_QUOTE")

        raw_value = candidate["raw_value"]

        if raw_value is None:
            raise ValueError("INVALID_RAW_VALUE")

        if isinstance(raw_value, str) and not raw_value.strip():
            raise ValueError("INVALID_RAW_VALUE")


def validate_classification_response(
    response: ClassificationResponse,
    request: ClassificationRequest,
) -> None:
    """LLM의 문맥 판단 응답을 검증한다."""

    validate_classification_request(request)

    require_object(response, "classification_response")

    validate_keys(
        response,
        {"classifications"},
        set(),
        "classification_response",
    )

    classifications = response["classifications"]

    if not isinstance(classifications, list):
        raise ValueError("INVALID_CLASSIFICATIONS")

    expected_ids = {
        candidate["candidate_id"]
        for candidate in request["candidates"]
    }

    seen_ids = set()

    for item in classifications:
        require_object(item, "classification")

        validate_keys(
            item,
            {
                "candidate_id",
                "subject",
                "context",
                "assertion",
            },
            set(),
            "classification",
        )

        candidate_id = item["candidate_id"]

        require_string(candidate_id, "candidate_id")

        if candidate_id not in expected_ids:
            raise ValueError("UNKNOWN_CANDIDATE_ID")

        if candidate_id in seen_ids:
            raise ValueError("DUPLICATE_CLASSIFICATION_ID")

        seen_ids.add(candidate_id)

        if (
            not isinstance(item["subject"], str)
            or item["subject"] not in SUBJECTS
        ):
            raise ValueError("INVALID_SUBJECT")

        if (
            not isinstance(item["context"], str)
            or item["context"] not in CONTEXTS
        ):
            raise ValueError("INVALID_CONTEXT")

        if (
            not isinstance(item["assertion"], str)
            or item["assertion"] not in ASSERTIONS
        ):
            raise ValueError("INVALID_ASSERTION")

    if seen_ids != expected_ids:
        raise ValueError("MISSING_CLASSIFICATIONS")