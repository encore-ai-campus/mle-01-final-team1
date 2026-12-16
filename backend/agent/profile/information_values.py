from typing import Any

from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.supervisor.tools.profile_fields import (
    validate_profile,
)
from agent.supervisor.node_planning.registry import REGISTRY
from agent.supervisor.context.intake import check_value


def validate_information_value(field: str, value: Any) -> None:
    """Validate an already normalized information value."""

    resolved = resolve_information_field(field)
    canonical_field = resolved["field"]
    category = resolved["category"]

    # Missing information is not an available value.
    if value is None:
        raise ValueError("Information value is missing")

    # Profile fields reuse the existing profile schema.
    if category == "profile":
        domain, leaf = canonical_field.split(".", 1)

        validate_profile(domain, {leaf: value})
        return

    # Age is a view-only field.
    if category == "derived":
        if canonical_field == "basic_profile.age":
            if type(value) is int and 0 <= value <= 120:
                return

        raise ValueError("Invalid derived information value")

    # Consultation fields reuse template requirements.
    requirements = [
        requirement
        for template in REGISTRY.values()
        for requirement in template.requirements
        if requirement.field == canonical_field
    ]

    if not requirements:
        raise ValueError("Unknown consultation requirement")

    # Do not silently choose between conflicting field types.
    kinds = {requirement.kind for requirement in requirements}

    if len(kinds) != 1:
        raise ValueError("Conflicting consultation field types")

    try:
        valid = check_value(requirements[0], value)
    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
        raise ValueError("Invalid information value") from exc

    if not valid:
        raise ValueError(
            f"Invalid information value for {canonical_field}"
        )