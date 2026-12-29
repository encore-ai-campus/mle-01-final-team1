from copy import deepcopy

from agent.profile.information_conflict import same_value
from agent.profile.result_validation import (
    information_key,
)
from agent.profile.consistency_validation import (
    validate_prepare_context_consistency,
)


VERSION = "profile.prepare_context.v1"

MISSING_STATUS_MAP = {
    "missing": "missing",
    "not_loaded": "unavailable",
    "failed": "failed",
    "declined": "declined",
    "ambiguous": "ambiguous",
    "invalid": "invalid",
    "not_applicable": "unavailable",
}


def convert_response_scope(scope):
    if scope == {"scope_type": "global"}:
        return "authenticated_profile"

    if scope["scope_type"] == "task":
        return "template:" + scope["scope_id"]

    raise ValueError("Unsupported response scope")


def convert_available_information(
    observation,
    converted,
    provenance,
):
    """Convert an available fact without inventing its origin."""

    key = information_key(observation)
    scope = convert_response_scope(observation["scope"])

    row = {
        "scope": scope,
        "field": observation["field"],
        "value": deepcopy(observation["value"]),
    }

    source = observation["source"]
    reference = observation.get("source_ref")
    quote = observation.get("quote")

    # 1. Preserve a matching trusted server fact.
    previous = provenance.get(key)

    if (
        previous
        and reference == previous["source_ref"]
        and same_value(
            observation["value"],
            previous["value"],
        )
        and (
            source,
            previous["source"],
        ) in {
            ("profile_db", "authenticated_profile"),
            ("current_consultation", "validated_session"),
            ("current_consultation", "derived"),
            ("user_input", "user_confirmation"),
        }
    ):
        row["source"] = previous["source"]
        row["source_ref"] = previous["source_ref"]

        if previous.get("quote"):
            row["quote"] = previous["quote"]

        return row

    # 2. Current user-reported information.
    if source == "user_input":
        if (
            reference != converted["turn_id"]
            or not isinstance(quote, str)
            or not quote.strip()
            or quote not in converted["user_text"]
            or len(quote) > 500
        ):
            raise ValueError(
                "Unverified current information"
            )

        row["source"] = "current_message"
        row["source_ref"] = reference
        row["quote"] = quote

        return row

    # 3. Authenticated profile read.
    if source == "profile_db":
        if scope != "authenticated_profile":
            raise ValueError("Profile scope mismatch")

        row["source"] = "authenticated_profile"

        # Request identifier for the authenticated read.
        # This is not a DB commit receipt.
        row["source_ref"] = (
            reference or converted["request_id"]
        )

        return row

    raise ValueError("Unsupported information provenance")


def convert_prepare_response(execution):
    """Translate the internal result into the Supervisor wire contract."""

    converted = execution["converted_request"]
    result = execution["internal_result"]
    provenance = execution["provenance"]

    internal_request = converted["internal_request"]

    validate_prepare_context_consistency(
        internal_request,
        result,
    )

    # Convert confirmed persistence receipts independently
    # from the requested consultation information.
    profile_updates = []

    for item in result["profile_updates"]:
        if item["status"] not in {"saved", "updated"}:
            continue

        source_ref = item.get("source_ref")

        if not isinstance(source_ref, str) or not source_ref.strip():
            raise ValueError("Missing profile save source ref")

        domain, field = item["field"].split(".", 1)

        if domain not in {"basic_profile", "financial_profile"}:
            raise ValueError("Unsupported profile update domain")

        profile_updates.append({
            "field": item["field"],
            "value": deepcopy(item["value"]),
            "status": item["status"],
            "source_ref": source_ref,
        })

    memory_context = deepcopy(
        execution.get("memory_context", [])
    )

    if not isinstance(memory_context, list):
        raise ValueError("Invalid scoped memory context")

    expected_scopes = {
        spec["scope"]
        for spec in converted["memory_scopes"]
    }

    actual_scopes = [
        row["scope"]
        for row in memory_context
    ]

    if (
        set(actual_scopes) != expected_scopes
        or len(actual_scopes) != len(set(actual_scopes))
    ):
        raise ValueError("Memory scope mismatch")

    memory_by_scope = {
        row["scope"]: row
        for row in memory_context
    }

    required_memory_unresolved = any(
        spec["policy"] == "required"
        and memory_by_scope[spec["scope"]]["reference_status"]
            != "resolved"
        for spec in converted["memory_scopes"]
    )

    requested = {
        information_key(item): item
        for item in internal_request[
            "information_requests"
        ]
    }

    resolved = []
    missing = []
    questions = []

    for observation in result["resolved_information"]:
        key = information_key(observation)

        if key not in requested:
            continue

        if observation["status"] == "available":
            row = convert_available_information(observation, converted, provenance)
            span = execution.get("source_spans", {}).get(key)
            if span and row["source"] == "current_message":
                row["source_span"] = list(span)
            resolved.append(row)
        else:
            missing.append({
                "scope": convert_response_scope(
                    observation["scope"]
                ),
                "field": observation["field"],
                "status": MISSING_STATUS_MAP[
                    observation["status"]
                ],
            })

    if converted["allow_user_question"]:
        for question in result["pending_questions"]:
            questions.append({
                "scope": convert_response_scope(
                    question["scope"]
                ),
                "fields": [question["field"]],
                "question": question["question"],
            })

    status = result["status"]

    if status == "ready" and missing:
        status = "ready_with_gaps"

    if status in {"ready", "ready_with_gaps"}:
        if required_memory_unresolved:
            status = "failed"

        elif any(
            row["retrieval_status"] in {
                "failed", "access_denied",
            }
            for row in memory_context
        ):
            status = "ready_with_gaps"

    if status == "waiting_for_user" and not questions:
        status = "failed"

    return {
        "contract_version": VERSION,
        "request_id": converted["request_id"],
        "consultation_id": converted["consultation_id"],
        "turn_id": converted["turn_id"],
        "status": status,
        "resolved_information": resolved,
        "missing_information": missing,
        "memory_context": memory_context,
        "pending_questions": questions,
        "profile_updates": profile_updates,
    }
