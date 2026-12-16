from copy import deepcopy

from agent.profile.supervisor_request_adapter import (
    convert_scope,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.result_validation import (
    information_key,
    validate_information_result,
)
from agent.profile.information_conflict import same_value


SOURCE_MAP = {
    "authenticated_profile": "profile_db",
    "validated_session": "current_consultation",
    "derived": "current_consultation",
    "user_confirmation": "user_input",
}


def _require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Invalid {field}")


def _observation(row, source):
    field = resolve_information_field(
        row["field"]
    )["field"]

    result = {
        "field": field,
        "scope": convert_scope(row["scope"]),
        "status": "available",
        "value": deepcopy(row["value"]),
        "source": source,
    }

    reference = row.get("question_id", row.get("source_ref"))

    _require_text(reference, "source_ref")
    result["source_ref"] = reference

    if "quote" in row:
        _require_text(row["quote"], "quote")
        result["quote"] = row["quote"]

    validate_information_result(result)

    return result


def convert_supervisor_observations(converted):
    """Convert trusted server facts without losing provenance."""

    allowed = {
        information_key(item)
        for item in converted["internal_request"][
            "information_requests"
        ]
    }

    prior = {}
    answers = {}
    provenance = {}

    # 1. Convert server-validated answers first.
    for row in converted["validated_answers"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid validated answer")

        _require_text(
            row.get("question_id"),
            "question_id",
        )

        observation = _observation(
            row,
            "user_input",
        )

        key = information_key(observation)

        if key not in allowed:
            raise ValueError("Unrequested answer")

        if key in answers:
            raise ValueError("Duplicate validated answer")

        answers[key] = observation

        provenance[key] = {
            "source": "user_confirmation",
            "source_ref": row["question_id"],
            "scope": row["scope"],
            "field": row["field"],
            "value": deepcopy(row["value"]),
        }

    # 2. Convert previously acquired information.
    seen = set()

    for row in converted["known_information"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid known information")

        source = row.get("source")

        if source not in SOURCE_MAP:
            raise ValueError("Untrusted information source")

        _require_text(
            row.get("source_ref"),
            "source_ref",
        )

        if (
            source == "authenticated_profile"
            and row["scope"] != "authenticated_profile"
        ):
            raise ValueError("Profile scope mismatch")

        observation = _observation(
            row,
            SOURCE_MAP[source],
        )

        key = information_key(observation)

        if key not in allowed:
            raise ValueError("Unrequested known information")

        if key in seen:
            raise ValueError("Duplicate known information")

        seen.add(key)

        if source == "user_confirmation":
            if key not in answers:
                raise ValueError("Unverified confirmation")

            if (
                not same_value(
                    observation["value"],
                    answers[key]["value"],
                )
                or row["source_ref"]
                != provenance[key]["source_ref"]
            ):
                raise ValueError("Confirmation mismatch")

            continue

        # A validated answer supersedes an old profile value.
        # Conflicting non-profile seed facts are rejected.
        if key in answers:
            if (
                source != "authenticated_profile"
                and not same_value(
                    observation["value"],
                    answers[key]["value"],
                )
            ):
                raise ValueError("Conflicting validated answer")

            continue

        prior[key] = observation

        evidence = {
            "source": source,
            "source_ref": row["source_ref"],
            "scope": row["scope"],
            "field": row["field"],
            "value": deepcopy(row["value"]),
        }

        if "quote" in row:
            _require_text(row["quote"], "quote")
            evidence["quote"] = row["quote"]

        provenance[key] = evidence

    return {
        "prior_observations": list(prior.values()),
        "answer_observations": list(answers.values()),
        "provenance": provenance,
    }
