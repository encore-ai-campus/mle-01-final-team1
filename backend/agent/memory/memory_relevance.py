import math
from copy import deepcopy

from .memory_record_policy import MEMORY_ORIGIN
from .memory_search_validation import (
    validate_memory_search_request,
)
from agent.profile.result_validation import (
    validate_memory_context_result,
)


DEFAULT_SIMILARITY_THRESHOLD = 0.5
DEFAULT_CONTEXT_LIMIT = 3

INACTIVE_STATUSES = {
    "expired",
    "superseded",
    "deleted",
    "inactive",
    "revoked",
}


def _result(status, memories=None):
    return {
        "retrieval_status": status,
        "retrieved_memories": memories or [],
    }


def _is_relevant(item, request, threshold):
    metadata = item.get("metadata")

    if not isinstance(metadata, dict):
        raise ValueError("Invalid memory metadata")

    if metadata.get("origin") != MEMORY_ORIGIN:
        return False

    if item.get("memory_type") not in request["memory_types"]:
        return False

    status = metadata.get("status")

    if status is not None:
        if not isinstance(status, str):
            raise ValueError("Invalid memory status")

        if status.strip().lower() in INACTIVE_STATUSES:
            return False

    for field in ("consultation_id", "event_id"):
        if field in request:
            if item.get(field) != request[field]:
                return False

    if "recommendation_category" in request:
        category = request["recommendation_category"]

        recommendations = metadata.get("recommendations")

        if not isinstance(recommendations, list):
            return False

        expected_agent = (
            "policy" if category == "youth_policy"
            else "product"
        )

        if not any(
            isinstance(row, dict)
            and row.get("category") == category
            and row.get("agent") == expected_agent
            for row in recommendations
        ):
            return False

    if "decision" in request:
        if metadata.get("decision") != request["decision"]:
            return False

    mode = request["search_mode"]

    if mode == "keyword":
        content = item.get("content")

        if not isinstance(content, str):
            raise ValueError("Invalid memory content")

        if request["query"].lower() not in content.lower():
            return False

    if mode in {"semantic", "hybrid"}:
        score = item.get("similarity_score")

        if (
            type(score) not in (int, float)
            or not math.isfinite(score)
            or not -1 <= score <= 1
        ):
            raise ValueError("Invalid similarity score")

        if score < threshold:
            return False

    return True


def _to_context_memory(item):
    """Project a search result into the Profile Memory contract."""

    memory = {
        field: deepcopy(item[field])
        for field in (
            "memory_id",
            "memory_type",
            "content",
            "source_ref",
            "consultation_id",
            "target_ref",
            "similarity_score",
        )
        if field in item
    }

    metadata = deepcopy(item["metadata"])

    for field in ("event_id", "created_at", "event_at"):
        if field in item:
            metadata[field] = deepcopy(item[field])

    memory["metadata"] = metadata

    return memory


def select_relevant_memories(
    request,
    search_result,
    *,
    similarity_threshold=DEFAULT_SIMILARITY_THRESHOLD,
    context_limit=DEFAULT_CONTEXT_LIMIT,
):
    """Filter retrieved memories without DB or LLM calls."""

    try:
        request = validate_memory_search_request(request)

        if (
            type(similarity_threshold) not in (int, float)
            or not math.isfinite(similarity_threshold)
            or not 0 <= similarity_threshold <= 1
        ):
            raise ValueError("Invalid similarity threshold")

        if (
            type(context_limit) is not int
            or not 1 <= context_limit <= 20
        ):
            raise ValueError("Invalid context limit")

        if not isinstance(search_result, dict):
            raise ValueError("Invalid search result")

        status = search_result.get("retrieval_status")

        if status == "access_denied":
            return _result("access_denied")

        if search_result.get("search_mode") != request["search_mode"]:
            raise ValueError("Search mode mismatch")

        items = search_result.get("retrieved")

        if not isinstance(items, list):
            raise ValueError("Invalid retrieved memories")

        if status in {"failed", "no_match"}:
            if items:
                raise ValueError("Unexpected memory items")

            return _result(status)

        if status != "found" or not items:
            raise ValueError("Invalid search status")

        selected = []
        seen = set()

        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Invalid memory item")

            if not _is_relevant(
                item,
                request,
                similarity_threshold,
            ):
                continue

            memory = _to_context_memory(item)

            validate_memory_context_result(
                _result("found", [memory])
            )

            memory_id = memory["memory_id"]

            if memory_id in seen:
                continue

            seen.add(memory_id)
            selected.append(memory)

        selected = selected[
            :min(context_limit, request["limit"])
        ]

        result = _result(
            "found" if selected else "no_match",
            selected,
        )

        validate_memory_context_result(result)

        return result

    except (ValueError, TypeError, KeyError, ArithmeticError):
        return _result("failed")
