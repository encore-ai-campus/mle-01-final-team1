from copy import deepcopy

from agent.profile.contracts import InformationResult
from agent.profile.result_validation import (
    information_key,
    validate_information_result,
)
from agent.profile.information_conflict import same_value


SOURCE_PRIORITY = {
    "profile_db": 1,
    "current_consultation": 2,
    "user_input": 3,
    "temporary_scenario": 4,
}


def resolve_information_priority(
    observations: list[InformationResult],
) -> list[InformationResult]:
    """Resolve information within the same field and scope."""

    if not isinstance(observations, list):
        raise ValueError("Invalid information observations")

    grouped = {}

    for observation in observations:
        validate_information_result(observation)

        if observation.get("source") == "temporary_scenario":
            if observation["scope"]["scope_type"] != "scenario":
                raise ValueError(
                    "Temporary information requires scenario scope"
                )

        key = information_key(observation)

        grouped.setdefault(key, []).append(
            deepcopy(observation)
        )

    results = []

    for items in grouped.values():
        available = [
            item for item in items
            if item["status"] == "available"
        ]

        if available:
            highest_priority = max(
                SOURCE_PRIORITY[item["source"]]
                for item in available
            )

            selected = [
                item for item in available
                if SOURCE_PRIORITY[item["source"]]
                == highest_priority
            ]

            first = selected[0]

            if any(
                not same_value(
                    first["value"],
                    item["value"],
                )
                for item in selected[1:]
            ):
                results.append({
                    "field": first["field"],
                    "scope": deepcopy(first["scope"]),
                    "status": "ambiguous",
                    "reason": "conflicting_information",
                })
                continue

            # Do not silently reuse old values when newer
            # information is explicitly unresolved or declined.
            blockers = [
                item for item in items
                if (
                    item["status"] in {
                        "ambiguous", "invalid", "declined",
                    }
                    or (
                        item["status"] == "missing"
                        and item.get("reason") == "user_does_not_know"
                    )
                )
                and item.get("source") in {
                    "user_input", "current_consultation",
                    "temporary_scenario",
                }
                and SOURCE_PRIORITY[item["source"]]
                >= highest_priority
            ]

            if blockers:
                results.append(max(
                    blockers,
                    key=lambda item: (
                        SOURCE_PRIORITY[item["source"]]
                    ),
                ))
                continue

            results.append(first)
            continue

        # No usable value exists.
        status_priority = {
            "declined": 7,
            "ambiguous": 6,
            "invalid": 5,
            "failed": 4,
            "not_loaded": 3,
            "missing": 2,
            "not_applicable": 1,
        }

        results.append(max(
            items,
            key=lambda item: (
                status_priority[item["status"]],
                SOURCE_PRIORITY.get(item.get("source"), 0),
            ),
        ))

    for result in results:
        validate_information_result(result)

    return results




def protect_validated_answers(
    observations,
    answer_observations,
):
    """Protect server-validated answers within their exact scope."""

    protected = {}

    for answer in answer_observations:
        validate_information_result(answer)

        if (
            answer["status"] != "available"
            or answer.get("source") != "user_input"
        ):
            raise ValueError("Invalid validated answer")

        key = information_key(answer)

        if key in protected:
            raise ValueError("Duplicate validated answer")

        protected[key] = deepcopy(answer)

    results = []

    for observation in observations:
        validate_information_result(observation)

        key = information_key(observation)

        if key not in protected:
            results.append(deepcopy(observation))
            continue

        answer = protected[key]

        # Do not silently discard contradictory current input.
        if (
            observation.get("source") == "user_input"
            and observation["status"] == "available"
            and not same_value(
                observation["value"],
                answer["value"],
            )
        ):
            raise ValueError(
                "Conflict with validated user answer"
            )

        if (
            observation.get("source") == "user_input"
            and observation["status"] in {
                "ambiguous", "invalid", "declined",
            }
        ):
            raise ValueError(
                "Unresolved conflict with validated answer"
            )

    results.extend(protected.values())

    return results
