from copy import deepcopy

from agent.profile.information_resolution import (
    ResolvedCandidate,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.information_conflict import (
    same_value,
)


def canonical_field(candidate: ResolvedCandidate) -> str:
    return resolve_information_field(
        candidate["information"]["field"]
    )["field"]


def is_global_candidate(candidate: ResolvedCandidate) -> bool:
    scope = candidate["information"].get(
        "scope",
        {"scope_type": "global"},
    )

    return scope == {"scope_type": "global"}


def is_potential_profile_fact(
    candidate: ResolvedCandidate,
) -> bool:
    information = candidate["information"]

    return (
        information["subject"] in {"self", "unknown"}
        and information["context"] in {"actual", "unknown"}
        and information["assertion"] != "question"
        and is_global_candidate(candidate)
    )


def get_blocking_reason(
    candidate: ResolvedCandidate,
    other: ResolvedCandidate,
) -> str | None:
    if canonical_field(candidate) != canonical_field(other):
        return None

    if not is_potential_profile_fact(other):
        return None

    information = other["information"]

    # Negation and correction require explicit resolution.
    if information["assertion"] in {
        "correction", "negation",
    }:
        return "unresolved_correction_or_negation"

    # Uncertain competing information blocks persistence.
    if other["status"] == "needs_clarification":
        return "unresolved_competing_information"

    # Compare actual profile candidates even when their
    # original scope representations were different.
    if other["status"] == "profile_candidate":
        if not same_value(
            candidate["information"]["value"],
            information["value"],
        ):
            return "conflicting_profile_values"

    return None


INCOME_FIELDS = frozenset({
    "financial_profile.monthly_net_income_krw",
    "financial_profile.annual_gross_income_krw",
})


def apply_profile_save_safety(
    candidates: list[ResolvedCandidate],
    *,
    unresolved_income_candidates: list[dict] | None = None,
) -> list[ResolvedCandidate]:
    """Block unsafe profile candidates without writing to DB."""

    results = deepcopy(candidates)

    # Evaluate against the original batch to avoid
    # order-dependent decisions.
    for index, candidate in enumerate(candidates):
        if candidate["status"] != "profile_candidate":
            continue

        if not is_global_candidate(candidate):
            results[index]["status"] = "needs_clarification"
            results[index]["reason"] = "non_global_profile_candidate"
            continue

        if (
            unresolved_income_candidates
            and canonical_field(candidate) in INCOME_FIELDS
        ):
            results[index]["status"] = "needs_clarification"
            results[index]["reason"] = "unresolved_income_information"
            continue

        for other_index, other in enumerate(candidates):
            if index == other_index:
                continue

            reason = get_blocking_reason(
                candidate,
                other,
            )

            if reason is not None:
                results[index]["status"] = "needs_clarification"
                results[index]["reason"] = reason
                break

    return results

