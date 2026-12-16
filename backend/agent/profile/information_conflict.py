from copy import deepcopy

from agent.profile.information_resolution import (
    ResolvedCandidate,
)
from agent.profile.information_fields import (
    resolve_information_field,
)


USABLE_STATUSES = frozenset({
    "profile_candidate",
    "consultation_only",
    "temporary_only",
})


def same_value(left, right) -> bool:
    return type(left) is type(right) and left == right


def conflict_key(candidate: ResolvedCandidate):
    information = candidate["information"]

    field = resolve_information_field(
        information["field"]
    )["field"]

    scope = information.get("scope", {})

    return (
        field,
        information["subject"],
        information["context"],
        scope.get("scope_type"),
        scope.get("scope_id"),
    )


def detect_information_conflicts(
    candidates: list[ResolvedCandidate],
) -> list[ResolvedCandidate]:
    """Detect conflicting values without writing profiles."""

    results = deepcopy(candidates)
    groups = {}

    # 1. Group usable information by field and context.
    for index, candidate in enumerate(results):
        if candidate["status"] not in USABLE_STATUSES:
            continue

        information = candidate["information"]

        if information["status"] != "extracted":
            continue

        key = conflict_key(candidate)
        groups.setdefault(key, []).append(index)

    # 2. Detect conflicts and duplicates.
    for indexes in groups.values():
        if len(indexes) < 2:
            continue

        first_value = results[indexes[0]]["information"]["value"]

        conflicting = any(
            not same_value(
                first_value,
                results[index]["information"]["value"],
            )
            for index in indexes[1:]
        )

        if conflicting:
            for index in indexes:
                candidate = results[index]

                candidate["status"] = "needs_clarification"
                candidate["reason"] = "conflicting_information"

            continue

        # 3. Keep the first identical candidate.
        for index in indexes[1:]:
            results[index]["status"] = "ignored"
            results[index]["reason"] = "duplicate_information"

    return results
