from typing import Any

from agent.profile.contract_validation import (
    ProfileContractError,
    validate_prepare_context_request,
)

from agent.profile.result_validation import (
    information_key,
    validate_prepare_context_result,
)

from agent.profile.information_conditions import (
    evaluate_condition,
)


def validate_prepare_context_consistency(
    request: Any,
    result: Any,
) -> None:
    validate_prepare_context_request(request)
    validate_prepare_context_result(result)

    requested = {
        information_key(item): item
        for item in request["information_requests"]
    }

    resolved = {
        information_key(item): item
        for item in result["resolved_information"]
    }

    missing = {
        information_key(item): item
        for item in result["missing_required_fields"]
    }

    # Missing fields must correspond to original requests.
    for key, item in missing.items():
        original = requested.get(key)

        if original is None:
            raise ProfileContractError(
                "Missing field was not requested"
            )

        if item["requirement"] != original["requirement"]:
            raise ProfileContractError(
                "Requirement type was changed"
            )

        if item.get("condition") != original.get("condition"):
            raise ProfileContractError(
                "Request condition was changed"
            )

    for key, item in requested.items():
        observation = resolved.get(key)
        requirement = item["requirement"]

        # Every requested field must have a result.
        if observation is None:
            raise ProfileContractError(
                "Requested information result is missing"
            )

        status = observation["status"]

        if requirement == "optional":
            if key in missing:
                raise ProfileContractError(
                    "Optional field cannot block context"
                )
            continue

        if requirement == "required":
            if status == "not_applicable":
                raise ProfileContractError(
                    "Required field cannot be not_applicable"
                )

            if status != "available" and key not in missing:
                raise ProfileContractError(
                    "Unavailable required field must be reported"
                )

            continue

        condition = item["condition"]

        condition_key = information_key(
            {
                "field": condition["field"],
                "scope": condition.get(
                    "scope",
                    item["scope"],
                ),
            }
        )

        condition_info = resolved.get(condition_key)

        if condition_info is None:
            condition_status = "unknown"
        else:
            condition_status = evaluate_condition(
                condition,
                status=condition_info["status"],
                value=condition_info.get("value"),
            )

        if condition_status == "matched":
            if status == "not_applicable":
                raise ProfileContractError(
                    "Matched condition requires information"
                )

            if status != "available" and key not in missing:
                raise ProfileContractError(
                    "Missing conditional information"
                )

        elif condition_status == "not_matched":
            if status != "not_applicable" or key in missing:
                raise ProfileContractError(
                    "Unmatched condition must be not_applicable"
                )

        else:
            if result["status"] == "ready":
                raise ProfileContractError(
                    "Unresolved condition cannot be ready"
                )

            if status == "not_applicable":
                raise ProfileContractError(
                    "Unknown condition cannot be not_applicable"
                )

            if key in missing:
                raise ProfileContractError(
                    "Unknown condition cannot require target field"
                )

    # Memory retrieval policy.
    policy = request["memory_policy"]
    retrieval_status = result["memory"]["retrieval_status"]

    if policy == "none":
        if retrieval_status != "not_requested":
            raise ProfileContractError(
                "Memory retrieval was not requested"
            )

    if policy == "required":
        if retrieval_status == "not_requested":
            raise ProfileContractError(
                "Required memory retrieval was not attempted"
            )
