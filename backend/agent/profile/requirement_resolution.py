from copy import deepcopy
from typing import TypedDict

from agent.profile.contracts import (
    InformationRequest,
    InformationResult,
)
from agent.profile.contract_validation import (
    validate_information_request,
)
from agent.profile.result_validation import (
    information_key,
    validate_information_result,
)
from agent.profile.information_conditions import (
    evaluate_condition,
)
from agent.profile.information_priority import (
    resolve_information_priority,
)


from agent.profile.information_dependencies import (
    order_information_requests,
)


class RequirementResolutionResult(TypedDict):
    resolved_information: list[InformationResult]
    missing_required_fields: list[InformationRequest]
    question_required_fields: list[InformationRequest]
    unavailable_required_fields: list[InformationRequest]
    unresolved_conditions: list[InformationRequest]


def resolve_requirements(
    requests: list[InformationRequest],
    observations: list[InformationResult],
) -> RequirementResolutionResult:
    """Determine whether consultation requirements are satisfied."""

    if not isinstance(requests, list):
        raise ValueError("Invalid information requests")

    requested = {}

    for request in order_information_requests(requests):
        validate_information_request(request)

        key = information_key(request)

        if key in requested:
            raise ValueError("Duplicate information request")

        requested[key] = deepcopy(request)

    observations = resolve_information_priority(
        observations
    )

    observation_map = {
        information_key(item): item
        for item in observations
    }

    resolved = []
    resolved_map = {}
    missing = []
    questions = []
    unavailable = []
    unresolved_conditions = []

    for key, request in requested.items():
        observation = deepcopy(
            observation_map.get(
                key,
                {
                    "field": request["field"],
                    "scope": deepcopy(request["scope"]),
                    "status": "not_loaded",
                },
            )
        )

        requirement = request["requirement"]

        if requirement == "conditional":
            condition = request["condition"]

            condition_key = information_key({
                "field": condition["field"],
                "scope": condition.get(
                    "scope",
                    request["scope"],
                ),
            })

            condition_info = resolved_map.get(
                condition_key,
                observation_map.get(condition_key),
            )

            condition_status = (
                evaluate_condition(
                    condition,
                    status=condition_info["status"],
                    value=condition_info.get("value"),
                )
                if condition_info is not None
                else "unknown"
            )

            if condition_status == "not_matched":
                observation = {
                    "field": request["field"],
                    "scope": deepcopy(request["scope"]),
                    "status": "not_applicable",
                    "reason": "condition_not_matched",
                }

                resolved.append(observation)
                resolved_map[key] = observation
                continue

            if condition_status == "unknown":
                unresolved_conditions.append(
                    deepcopy(request)
                )

                observation = {
                    "field": request["field"],
                    "scope": deepcopy(request["scope"]),
                    "status": "not_loaded",
                    "reason": "condition_unresolved",
                }

                resolved.append(observation)
                resolved_map[key] = observation
                continue

        if (
            requirement != "optional"
            and observation["status"] == "not_applicable"
        ):
            observation = {
                "field": request["field"],
                "scope": deepcopy(request["scope"]),
                "status": "not_loaded",
                "reason": "required_information_unavailable",
            }

        resolved.append(observation)
        resolved_map[key] = observation

        if requirement == "optional":
            continue

        status = observation["status"]

        if status == "available":
            continue

        missing.append(deepcopy(request))

        if (
            status == "missing"
            and observation.get("reason") == "user_does_not_know"
            and observation.get("source") in {
                "user_input",
                "current_consultation",
                "temporary_scenario",
            }
        ):
            unavailable.append(deepcopy(request))

        elif status in {"missing", "ambiguous"}:
            questions.append(deepcopy(request))

        elif (
            status == "invalid"
            and observation.get("source") in {
                "user_input",
                "current_consultation",
                "temporary_scenario",
            }
        ):
            questions.append(deepcopy(request))

        else:
            unavailable.append(deepcopy(request))

    # Preserve observations used to evaluate conditions.
    resolved_keys = {
        information_key(item)
        for item in resolved
    }

    for request in requested.values():
        if request["requirement"] != "conditional":
            continue

        condition = request["condition"]

        key = information_key({
            "field": condition["field"],
            "scope": condition.get(
                "scope",
                request["scope"],
            ),
        })

        if key not in resolved_keys and key in observation_map:
            resolved.append(
                deepcopy(observation_map[key])
            )
            resolved_keys.add(key)

    for item in resolved:
        validate_information_result(item)

    return {
        "resolved_information": resolved,
        "missing_required_fields": missing,
        "question_required_fields": questions,
        "unavailable_required_fields": unavailable,
        "unresolved_conditions": unresolved_conditions,
    }


