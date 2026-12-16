from typing import Any, Literal

from agent.profile.contracts import InformationCondition
from agent.profile.contract_validation import validate_condition
from agent.profile.information_values import validate_information_value


ConditionStatus = Literal[
    "matched",
    "not_matched",
    "unknown",
]


def evaluate_condition(
    condition: InformationCondition,
    *,
    status: str,
    value: Any = None,
) -> ConditionStatus:
    """Evaluate a condition using resolved information."""

    validate_condition(condition)

    field = condition["field"]
    operator = condition["operator"]

    # Validate the expected comparison value.
    if operator in ("equals", "not_equals"):
        validate_information_value(field, condition["value"])

    # Missing information is different from unavailable information.
    if status == "missing":
        if operator == "exists":
            return "not_matched"

        return "unknown"

    if status == "not_applicable":
        return "not_matched"

    if status != "available":
        return "unknown"

    # Invalid information must not determine a condition.
    try:
        validate_information_value(field, value)
    except ValueError:
        return "unknown"

    if operator == "exists":
        return "matched"

    expected = condition["value"]

    if operator == "equals":
        return "matched" if value == expected else "not_matched"

    if operator == "not_equals":
        return "matched" if value != expected else "not_matched"

    raise ValueError("Unsupported condition operator")
