from copy import deepcopy

from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.result_validation import (
    validate_information_result,
)


def project_information(
    candidates,
    *,
    turn_id,
    consultation_id,
):
    """Project resolved candidates into consultation observations."""

    if not isinstance(candidates, list):
        raise ValueError("Invalid candidates")

    for value in (turn_id, consultation_id):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid context identity")

    observations = []

    for candidate in candidates:
        information = candidate["information"]
        status = candidate["status"]

        if information["turn_id"] != turn_id:
            raise ValueError("Information turn mismatch")

        if status == "ignored":
            continue

        if information["subject"] != "self":
            continue

        if information["assertion"] in {
            "question", "negation",
        }:
            continue

        field = resolve_information_field(
            information["field"]
        )["field"]

        scope = deepcopy(information.get("scope"))

        context = information["context"]

        if context == "hypothetical":
            # Never promote hypothetical values to global facts.
            if not scope or scope.get("scope_type") != "scenario":
                continue

            source = "temporary_scenario"

        elif context == "consultation":
            expected_scope = {
                "scope_type": "consultation",
                "scope_id": consultation_id,
            }

            if scope is not None and scope != expected_scope:
                raise ValueError("Consultation scope mismatch")

            scope = expected_scope
            source = "user_input"

        elif context == "actual":
            expected_scope = {"scope_type": "global"}

            if scope is not None and scope != expected_scope:
                raise ValueError("Actual information scope mismatch")

            scope = expected_scope
            source = "user_input"

        else:
            # Unknown context must not become an actual fact.
            continue

        observation = {
            "field": field,
            "scope": scope,
            "source": source,
        }

        if status in {
            "profile_candidate",
            "consultation_only",
            "temporary_only",
        }:
            if information["status"] != "extracted":
                raise ValueError("Unresolved information")

            observation["status"] = "available"
            observation["value"] = deepcopy(
                information["value"]
            )

            quote = information.get("quote")

            if (
                not isinstance(quote, str)
                or not quote.strip()
                or len(quote) > 500
            ):
                raise ValueError(
                    "Invalid information provenance"
                )

            observation["source_ref"] = turn_id
            observation["quote"] = quote

        elif status == "needs_clarification":
            observation["status"] = (
                "invalid"
                if information["status"] == "invalid"
                else "ambiguous"
            )

            observation["reason"] = candidate["reason"]

        else:
            raise ValueError("Unknown candidate status")

        validate_information_result(observation)

        observations.append(observation)

    return observations
