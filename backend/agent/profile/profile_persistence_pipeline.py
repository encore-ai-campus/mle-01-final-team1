from datetime import date
from typing import Any, Callable, TypedDict

from agent.profile.contracts import InformationResult
from agent.profile.information_resolution import (
    ResolvedCandidate,
)
from agent.profile.information_conflict import (
    detect_information_conflicts,
)
from agent.profile.profile_save_safety import (
    apply_profile_save_safety,
)
from agent.profile.profile_read_planner import (
    plan_profile_reads,
)
from agent.profile.information_reader import (
    read_profile_information,
)
from agent.profile.profile_read_safety import (
    apply_profile_read_safety,
)
from agent.profile.profile_consistency_safety import (
    apply_profile_consistency_safety,
)


from agent.profile.profile_change_detection import (
    ProfileChangeDecision,
    detect_profile_change,
)
from agent.profile.profile_save_safety import canonical_field
from agent.profile.information_fields import resolve_information_field


class PersistencePipelineResult(TypedDict):
    decisions: list[ProfileChangeDecision]
    candidates: list[ResolvedCandidate]
    observations: list[InformationResult]


def count_profile_candidates(
    candidates: list[ResolvedCandidate],
) -> int:
    return sum(
        item["status"] == "profile_candidate"
        for item in candidates
    )


def stabilize_profile_candidates(
    candidates: list[ResolvedCandidate],
    observations: list[InformationResult],
    *,
    as_of: date,
    codebook: dict[str, Any] | None = None,
) -> list[ResolvedCandidate]:
    """Repeat safety checks until no more candidates are blocked."""

    results = candidates

    while True:
        previous_count = count_profile_candidates(results)

        results = apply_profile_consistency_safety(
            results,
            observations,
            as_of=as_of,
            codebook=codebook,
        )

        current_count = count_profile_candidates(results)

        if current_count == previous_count:
            return results

        if current_count > previous_count:
            raise RuntimeError(
                "Unexpected profile candidate promotion"
            )


def run_profile_persistence_pipeline(
    candidates: list[ResolvedCandidate],
    get_profile_fields: Callable[[list[str]], dict[str, Any]],
    *,
    as_of: date,
    codebook: dict[str, Any] | None = None,
    unresolved_income_candidates: list[dict] | None = None,
) -> PersistencePipelineResult:
    """Prepare safe persistence candidates without writing to DB."""

    if type(as_of) is not date:
        raise ValueError("Invalid reference date")

    # 1. Detect conflicting information.
    results = detect_information_conflicts(candidates)

    # Reuse the established conflict/read/cross-field safety checks for newly
    # verified actual consultation facts too. This is a validation shadow only:
    # every surviving shadow is demoted BEFORE change decisions are produced.
    from agent.profile.semantic_evidence import CONSULTATION_ONLY_REASON
    consultation_indexes = {
        i for i, item in enumerate(results)
        if item["status"] == "consultation_only"
        and item["reason"] == CONSULTATION_ONLY_REASON
    }
    for i in consultation_indexes:
        results[i]["status"] = "profile_candidate"

    # 2. Apply basic persistence safety rules.
    results = apply_profile_save_safety(
        results,
        unresolved_income_candidates=unresolved_income_candidates,
    )

    # 3. Determine required database reads.
    requests = plan_profile_reads(results)

    # 4. Read existing profile information.
    observations = read_profile_information(
        requests,
        get_profile_fields,
    )

    # 5. Block candidates with unavailable DB reads.
    results = apply_profile_read_safety(
        results,
        observations,
    )

    # 6. Recheck projected profile consistency.
    results = stabilize_profile_candidates(
        results,
        observations,
        as_of=as_of,
        codebook=codebook,
    )

    for i in consultation_indexes:
        if results[i]["status"] == "profile_candidate":
            results[i]["status"] = "consultation_only"

    # 7. Compare safe candidates with existing DB values.
    observation_map = {
        resolve_information_field(item["field"])["field"]: item
        for item in observations
        if item["scope"] == {"scope_type": "global"}
    }

    decisions = [
        detect_profile_change(
            candidate,
            observation_map.get(canonical_field(candidate)),
        )
        for candidate in results
        if candidate["status"] == "profile_candidate"
    ]

    return {
        "candidates": results,
        "observations": observations,
        "decisions": decisions,
    }


