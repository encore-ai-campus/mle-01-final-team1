from copy import deepcopy
from datetime import date
from typing import Any

from agent.profile.contracts import InformationResult
from agent.profile.result_validation import (
    validate_information_result,
)
from agent.profile.information_resolution import (
    ResolvedCandidate,
)
from agent.profile.information_conflict import same_value
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.profile_save_safety import (
    apply_profile_save_safety,
    canonical_field,
    is_global_candidate,
)
from agent.profile.cross_field_validation import (
    CHECKED_FIELDS,
    AGE,
    validate_cross_fields,
)


def apply_profile_consistency_safety(
    candidates: list[ResolvedCandidate],
    existing_information: list[InformationResult],
    *,
    as_of: date,
    codebook: dict[str, Any] | None = None,
) -> list[ResolvedCandidate]:
    """Check projected profile values before persistence."""

    from agent.profile.profile_read_planner import (
        DEPENDENCY_GROUPS,
    )
    from agent.profile.profile_save_safety import (
        is_potential_profile_fact,
    )

    results = apply_profile_save_safety(candidates)

    unresolved_fields = {
        canonical_field(item)
        for item in results
        if is_potential_profile_fact(item)
        and (
            item["status"] == "needs_clarification"
            or item["information"]["assertion"]
            in {"correction", "negation"}
        )
    }

    for item in results:
        if item["status"] != "profile_candidate":
            continue

        field = canonical_field(item)

        for group in DEPENDENCY_GROUPS:
            if (
                field in group
                and unresolved_fields.intersection(group)
            ):
                item["status"] = "needs_clarification"
                item["reason"] = "unresolved_related_information"
                break

    existing_values = {}
    observed_fields = set()

    # 1. Collect trusted global profile observations.
    for observation in existing_information:
        validate_information_result(observation)

        field = resolve_information_field(
            observation["field"]
        )["field"]

        if field not in CHECKED_FIELDS or field == AGE:
            continue

        if observation["scope"] != {"scope_type": "global"}:
            continue

        if observation.get("source") != "profile_db":
            continue

        if observation["status"] not in {"available", "missing"}:
            continue

        if field in observed_fields:
            raise ValueError("Duplicate profile observation")

        observed_fields.add(field)

        if observation["status"] == "available":
            existing_values[field] = deepcopy(
                observation["value"]
            )

    # 2. Project new profile values without changing the DB.
    projected_values = deepcopy(existing_values)
    candidate_indexes = {}

    for index, candidate in enumerate(results):
        if candidate["status"] != "profile_candidate":
            continue

        field = canonical_field(candidate)

        if field not in CHECKED_FIELDS or field == AGE:
            continue

        value = candidate["information"]["value"]

        projected_values[field] = deepcopy(value)

        candidate_indexes.setdefault(field, []).append(index)

    # 3. Include explicit current age only for validation.
    ages = []

    for candidate in results:
        information = candidate["information"]

        if (
            canonical_field(candidate) == AGE
            and candidate["status"] == "consultation_only"
            and candidate["reason"] == "self_reported_age"
            and information["status"] == "extracted"
            and information["subject"] == "self"
            and information["context"] == "actual"
            and information["assertion"] == "statement"
            and is_global_candidate(candidate)
        ):
            ages.append(information["value"])

    if ages and all(same_value(ages[0], age) for age in ages):
        projected_values[AGE] = ages[0]

    # 4. Validate the projected profile.
    issues = validate_cross_fields(
        projected_values,
        as_of=as_of,
        codebook=codebook,
    )

    # 5. Block only new candidates related to detected issues.
    for issue in issues:
        for field in issue["fields"]:
            for index in candidate_indexes.get(field, []):
                results[index]["status"] = "needs_clarification"
                results[index]["reason"] = issue["reason"]

    return results

