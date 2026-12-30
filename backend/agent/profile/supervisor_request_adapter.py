from copy import deepcopy

from agent.profile.contract_validation import (
    validate_prepare_context_request,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.consultation.context_hints import validate_context_hints


CONTRACT_VERSION = "profile.prepare_context.v1"


def convert_scope(scope):
    """Convert a Supervisor scope into an internal information scope."""

    if scope == "authenticated_profile":
        return {"scope_type": "global"}

    if isinstance(scope, str) and scope.startswith("template:"):
        template_id = scope.split(":", 1)[1]

        if template_id.strip():
            return {
                "scope_type": "task",
                "scope_id": template_id,
            }

    raise ValueError("Unsupported Supervisor scope")


def convert_information_requests(request):
    """Preserve independent field and scope identities."""

    results = []
    seen = set()

    for group, requirement in (
        ("required_fields", "required"),
        ("optional_fields", "optional"),
    ):
        rows = request[group]

        if not isinstance(rows, list):
            raise ValueError("Invalid information request list")

        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Invalid information request")

            if row["source"] not in {
                "user", "profile", "consultation",
            }:
                raise ValueError("Unsupported information source")

            if row["stage"] == "evidence":
                raise ValueError("Evidence is not a Profile request")

            field = resolve_information_field(
                row["field"]
            )["field"]

            scope = convert_scope(row["scope"])

            if scope["scope_type"] == "task":
                if scope["scope_id"] not in request["template_ids"]:
                    raise ValueError("Unknown template scope")

            key = (
                field,
                scope["scope_type"],
                scope.get("scope_id"),
            )

            if key in seen:
                raise ValueError("Duplicate scoped information request")

            seen.add(key)

            results.append({
                "field": field,
                "requirement": requirement,
                "scope": scope,
            })

    return results


def convert_prepare_request(request):
    """Translate the versioned Supervisor request without executing I/O."""

    if not isinstance(request, dict):
        raise ValueError("Invalid Supervisor request")

    if request.get("contract_version") != CONTRACT_VERSION:
        raise ValueError("Unsupported contract version")

    if request.get("operation") != "prepare_context":
        raise ValueError("Invalid operation")

    for field in (
        "request_id",
        "consultation_id",
        "turn_id",
        "consultation_purpose",
        "latest_user_message",
    ):
        value = request.get(field)

        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Invalid {field}")

    for field in (
        "template_ids",
        "conditional_fields",
        "known_information",
        "validated_answers",
        "memory_scopes",
    ):
        if not isinstance(request.get(field), list):
            raise ValueError(f"Invalid {field}")

    for field in (
        "allow_long_term_memory",
        "allow_user_question",
    ):
        if type(request.get(field)) is not bool:
            raise ValueError(f"Invalid {field}")

    if request.get("memory_policy") not in {
        "none", "if_relevant", "required",
    }:
        raise ValueError("Invalid memory policy")

    internal = {
        "operation": "prepare_context",
        "consultation_purpose": request["consultation_purpose"],
        "information_requests": convert_information_requests(
            request
        ),
        # Scoped Memory retrieval is executed separately.
        "memory_policy": "none",
    }

    validate_prepare_context_request(internal)

    return {
        "internal_request": internal,
        "request_id": request["request_id"],
        "consultation_id": request["consultation_id"],
        "turn_id": request["turn_id"],
        "user_text": request["latest_user_message"],
        "original_user_query": request["user_query"],
        "context_hints": validate_context_hints(
            request["latest_user_message"], request.get("context_hints"),
        ),
        "objectives": deepcopy(request["objectives"]),
        "user_query": request["user_query"],
        "known_information": deepcopy(
            request["known_information"]
        ),
        "validated_answers": deepcopy(
            request["validated_answers"]
        ),
        "deferred_requirements": deepcopy(
            request["conditional_fields"]
        ),
        "memory_policy": request["memory_policy"],
        "memory_scopes": deepcopy(
            request["memory_scopes"]
        ),
        "allow_long_term_memory": request[
            "allow_long_term_memory"
        ],
        "allow_user_question": request[
            "allow_user_question"
        ],
    }
