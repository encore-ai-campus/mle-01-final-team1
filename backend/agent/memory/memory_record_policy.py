from agent.profile.contract_validation import (
    validate_record_memory_request,
)


MEMORY_ORIGIN = "finpath_consultation_memory_v1"

CONSULTATION_KINDS = frozenset({
    "recommendation",
    "financial_planning",
    "information_lookup",
    "general",
    "unknown",
})


def select_memory_types(
    request: dict,
    *,
    consultation_kind: str,
    is_hypothetical: bool,
    has_verified_recommendations: bool,
    has_meaningful_summary: bool,
    has_explicit_decision: bool,
) -> list[str]:
    """Select eligible memory types from trusted server context."""

    validate_record_memory_request(request)

    if consultation_kind not in CONSULTATION_KINDS:
        raise ValueError("Invalid consultation kind")

    flags = (
        is_hypothetical,
        has_verified_recommendations,
        has_meaningful_summary,
        has_explicit_decision,
    )

    if any(type(flag) is not bool for flag in flags):
        raise ValueError("Invalid memory policy flag")

    if is_hypothetical:
        return []

    event_type = request["event_type"]

    if event_type == "user_decision":
        if (
            has_explicit_decision
            and request.get("user_decision")
        ):
            return ["user_decision"]

        return []

    if consultation_kind not in {
        "recommendation",
        "financial_planning",
    }:
        return []

    if event_type != "consultation_completed":
        return []

    if request.get("response_status") not in {
        "completed",
        "partial",
    }:
        return []

    advice = request.get("final_advice")

    if (
        not isinstance(advice, dict)
        or advice.get("validation") != "passed"
    ):
        return []

    selected = []

    if has_meaningful_summary:
        selected.append("consultation_summary")

    if (
        consultation_kind == "recommendation"
        and has_verified_recommendations
    ):
        selected.append("recommendation")

    return selected
