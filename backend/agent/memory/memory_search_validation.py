from .memory_record_validation import MEMORY_TYPES


SEARCH_MODES = frozenset({
    "metadata",
    "semantic",
    "keyword",
    "hybrid",
})

DEFAULT_LIMIT = 5
MAX_LIMIT = 20

REQUIRED_FIELDS = {"purpose", "search_mode"}

OPTIONAL_FIELDS = {
    "query",
    "consultation_id",
    "event_id",
    "memory_types",
    "limit",
    "recommendation_category",
    "decision",
}


def _validate_text(value, field, max_length):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > max_length
        or "\x00" in value
    ):
        raise ValueError(f"Invalid {field}")

    return value.strip()


def validate_memory_search_request(request):
    if not isinstance(request, dict):
        raise ValueError("Invalid search request")

    keys = set(request)

    if not REQUIRED_FIELDS <= keys:
        raise ValueError("Missing required fields")

    if keys - REQUIRED_FIELDS - OPTIONAL_FIELDS:
        raise ValueError("Unknown search fields")

    purpose = _validate_text(
        request["purpose"], "purpose", 1200
    )

    mode = request["search_mode"]

    if not isinstance(mode, str) or mode not in SEARCH_MODES:
        raise ValueError("Invalid search mode")

    normalized = {
        "purpose": purpose,
        "search_mode": mode,
    }

    if mode in {"semantic", "keyword", "hybrid"}:
        normalized["query"] = _validate_text(
            request.get("query"), "query", 4000
        )
    elif "query" in request:
        raise ValueError("Metadata search does not accept query")

    for field in ("consultation_id", "event_id"):
        if field in request:
            normalized[field] = _validate_text(
                request[field], field, 200
            )

    memory_types = request.get(
        "memory_types", sorted(MEMORY_TYPES)
    )

    if not isinstance(memory_types, list) or not memory_types:
        raise ValueError("Invalid memory types")

    if any(
        not isinstance(item, str) or item not in MEMORY_TYPES
        for item in memory_types
    ):
        raise ValueError("Unsupported memory type")

    if len(memory_types) != len(set(memory_types)):
        raise ValueError("Duplicate memory types")

    normalized["memory_types"] = list(memory_types)

    if "recommendation_category" in request:
        category = request["recommendation_category"]

        if category not in (
            "savings", "deposit", "loan", "youth_policy",
        ):
            raise ValueError("Invalid recommendation category")

        if memory_types != ["recommendation"]:
            raise ValueError("Recommendation memory type required")

        normalized["recommendation_category"] = category

    if "decision" in request:
        decision = request["decision"]

        if decision not in (
            "accepted", "rejected", "deferred", "enrolled",
        ):
            raise ValueError("Invalid decision filter")

        if memory_types != ["user_decision"]:
            raise ValueError("User decision memory type required")

        normalized["decision"] = decision

    limit = request.get("limit", DEFAULT_LIMIT)

    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError("Invalid search limit")

    normalized["limit"] = limit

    return normalized
