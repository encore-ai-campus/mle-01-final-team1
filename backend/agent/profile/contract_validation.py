from typing import Any, get_args
from agent.profile.information_fields import resolve_information_field
from agent.profile.information_values import (
    validate_information_value,
)

from agent.profile.contracts import (
    RequirementType,
    MemoryPolicy,
)


class ProfileContractError(ValueError):
    """Invalid unified Profile Agent contract."""


def require_object(value: Any, label: str) -> None:
    if not isinstance(value, dict):
        raise ProfileContractError(f"{label}: object required")


def require_string(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ProfileContractError(
            f"{label}: nonempty string required"
        )


def validate_keys(
    value: dict,
    required: set[str],
    optional: set[str],
    label: str,
) -> None:
    if required - value.keys():
        raise ProfileContractError(
            f"{label}: required keys missing"
        )

    if value.keys() - required - optional:
        raise ProfileContractError(
            f"{label}: unknown keys"
        )


def validate_scope(scope: Any) -> None:
    require_object(scope, "scope")

    validate_keys(
        scope,
        required={"scope_type"},
        optional={"scope_id"},
        label="scope",
    )

    scope_type = scope["scope_type"]

    if scope_type not in (
        "global",
        "consultation",
        "scenario",
        "task",
    ):
        raise ProfileContractError("Invalid scope_type")

    if scope_type == "global":
        if "scope_id" in scope:
            raise ProfileContractError(
                "Global scope must not have scope_id"
            )
    else:
        require_string(
            scope.get("scope_id"),
            "scope_id",
        )

def validate_information_field(field: Any) -> str:
    require_string(field, "field")

    try:
        resolved = resolve_information_field(field)
    except ValueError as exc:
        raise ProfileContractError(
            f"Unknown information field: {field}"
        ) from exc

    return resolved["field"]


def validate_condition(condition: Any) -> None:
    require_object(condition, "condition")

    validate_keys(
        condition,
        required={"field", "operator"},
        optional={"value", "scope"},
        label="condition",
    )

    validate_information_field(condition["field"])

    operator = condition["operator"]

    if operator not in ("equals", "not_equals", "exists"):
        raise ProfileContractError(
            "Invalid condition operator"
        )

    if operator in ("equals", "not_equals"):
        if "value" not in condition:
            raise ProfileContractError(
                "Comparison condition requires value"
            )

        try:
            validate_information_value(
                condition["field"],
                condition["value"],
            )
        except ValueError as exc:
            raise ProfileContractError(
                "Invalid condition comparison value"
            ) from exc

    if operator == "exists" and "value" in condition:
        raise ProfileContractError(
            "Exists condition must not have value"
        )

    if "scope" in condition:
        validate_scope(condition["scope"])


def validate_information_request(request: Any) -> None:
    require_object(request, "information_request")

    validate_keys(
        request,
        required={"field", "requirement", "scope"},
        optional={"purpose", "condition"},
        label="information_request",
    )

    validate_information_field(request["field"])

    if request["requirement"] not in get_args(RequirementType):
        raise ProfileContractError(
            "Invalid requirement type"
        )

    validate_scope(request["scope"])

    if "purpose" in request:
        require_string(request["purpose"], "purpose")

    if request["requirement"] == "conditional":
        validate_condition(request.get("condition"))

    elif "condition" in request:
        raise ProfileContractError(
            "Only conditional requests may have condition"
        )


def validate_prepare_context_request(request: Any) -> None:
    require_object(request, "prepare_context")

    validate_keys(
        request,
        required={
            "operation",
            "consultation_purpose",
            "information_requests",
            "memory_policy",
        },
        optional={"memory_purpose"},
        label="prepare_context",
    )

    if request["operation"] != "prepare_context":
        raise ProfileContractError("Invalid operation")

    require_string(
        request["consultation_purpose"],
        "consultation_purpose",
    )

    requests = request["information_requests"]

    if not isinstance(requests, list):
        raise ProfileContractError(
            "information_requests must be a list"
        )

    seen = set()

    for item in requests:
        validate_information_request(item)

        scope = item["scope"]

        key = (
            validate_information_field(item["field"]),
            scope["scope_type"],
            scope.get("scope_id"),
        )

        if key in seen:
            raise ProfileContractError(
                "Duplicate field and scope"
            )

        seen.add(key)

    from agent.profile.information_dependencies import (
        validate_information_dependencies,
    )

    validate_information_dependencies(requests)

    policy = request["memory_policy"]

    if policy not in get_args(MemoryPolicy):
        raise ProfileContractError("Invalid memory_policy")

    purpose = request.get("memory_purpose")

    if policy == "none":
        if purpose is not None:
            raise ProfileContractError(
                "Memory purpose is not allowed for none policy"
            )
    else:
        require_string(purpose, "memory_purpose")


def validate_record_memory_request(request: Any) -> None:
    require_object(request, "record_memory")

    validate_keys(
        request,
        required={
            "operation",
            "event_id",
            "consultation_id",
            "turn_id",
            "event_type",
        },
        optional={
            "response_status",
            "final_advice",
            "user_decision",
        },
        label="record_memory",
    )

    if request["operation"] != "record_memory":
        raise ProfileContractError("Invalid operation")

    for field in ("event_id", "consultation_id", "turn_id"):
        require_string(request[field], field)

    event_type = request["event_type"]

    if event_type not in (
        "consultation_progress",
        "consultation_completed",
        "user_decision",
    ):
        raise ProfileContractError("Invalid event_type")

    response_status = request.get("response_status")

    if "response_status" in request:
        if response_status not in (
            "completed",
            "partial",
            "waiting_for_user",
        ):
            raise ProfileContractError(
                "Invalid response_status"
            )

    if "final_advice" in request:
        require_object(
            request["final_advice"],
            "final_advice",
        )

    decision = request.get("user_decision")

    if decision is not None:
        require_object(decision, "user_decision")

    if event_type == "consultation_completed":
        if response_status not in ("completed", "partial"):
            raise ProfileContractError(
                "Completed event requires completed or partial response"
            )

        if not request.get("final_advice"):
            raise ProfileContractError(
                "Completed event requires final_advice"
            )

    if event_type == "user_decision":
        if not decision:
            raise ProfileContractError(
                "Decision event requires user_decision"
            )
