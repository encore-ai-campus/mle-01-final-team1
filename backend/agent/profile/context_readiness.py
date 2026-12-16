from typing import Literal

from agent.profile.requirement_resolution import (
    RequirementResolutionResult,
)
from agent.profile.contracts import (
    PendingInformationQuestion,
)


ContextStatus = Literal[
    "ready",
    "waiting_for_user",
    "failed",
]


def determine_context_status(
    resolution: RequirementResolutionResult,
    pending_questions: list[PendingInformationQuestion],
) -> ContextStatus:
    """Determine whether the information context is ready."""

    if pending_questions:
        return "waiting_for_user"

    if resolution["missing_required_fields"]:
        return "failed"

    if resolution["unavailable_required_fields"]:
        return "failed"

    if resolution["unresolved_conditions"]:
        return "failed"

    return "ready"
