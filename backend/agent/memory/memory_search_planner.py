from .memory_search_validation import (
    validate_memory_search_request,
)


def build_memory_search_request(
    *,
    memory_policy,
    memory_purpose=None,
    query=None,
    exact_keyword=None,
    consultation_id=None,
    event_id=None,
    memory_types=None,
    recommendation_category=None,
    decision=None,
    latest=False,
    limit=5,
):
    """Build a memory search request without an additional LLM call."""

    if memory_policy not in (
        "none",
        "if_relevant",
        "required",
    ):
        raise ValueError("Invalid memory policy")

    if memory_policy == "none":
        return None

    if (
        not isinstance(memory_purpose, str)
        or not memory_purpose.strip()
    ):
        raise ValueError("Memory purpose required")

    if type(latest) is not bool:
        raise ValueError("Invalid latest flag")

    request = {
        "purpose": memory_purpose,
        "limit": limit,
    }

    if memory_types is not None:
        request["memory_types"] = memory_types

    if consultation_id is not None:
        request["consultation_id"] = consultation_id

    if event_id is not None:
        request["event_id"] = event_id

    if recommendation_category is not None:
        request["recommendation_category"] = recommendation_category

    if decision is not None:
        request["decision"] = decision

    # Exact keyword search can also use consultation filters.
    if exact_keyword is not None:
        request["search_mode"] = "keyword"
        request["query"] = exact_keyword

    # An explicit semantic query must not be silently discarded.
    elif query is not None:
        has_filters = any(
            field in request
            for field in (
                "consultation_id",
                "event_id",
                "memory_types",
            )
        )

        request["search_mode"] = (
            "hybrid" if has_filters else "semantic"
        )
        request["query"] = query

    elif (
        consultation_id is not None
        or event_id is not None
        or recommendation_category is not None
        or decision is not None
        or latest
    ):
        request["search_mode"] = "metadata"

    else:
        request["search_mode"] = "semantic"
        request["query"] = memory_purpose

    return validate_memory_search_request(request)
