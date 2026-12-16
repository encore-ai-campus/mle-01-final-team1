from agent.profile.contracts import InformationResult
from agent.profile.result_validation import (
    validate_information_result,
)
from agent.profile.information_resolution import (
    ResolvedCandidate,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.profile_save_safety import (
    apply_profile_save_safety,
)
from agent.profile.profile_read_planner import (
    plan_profile_reads,
)


def apply_profile_read_safety(
    candidates: list[ResolvedCandidate],
    observations: list[InformationResult],
) -> list[ResolvedCandidate]:
    """Block persistence when required DB reads are unavailable."""

    results = apply_profile_save_safety(candidates)

    observation_map = {}

    # 1. Collect global observations.
    for observation in observations:
        validate_information_result(observation)

        if observation["scope"] != {"scope_type": "global"}:
            continue

        field = resolve_information_field(
            observation["field"]
        )["field"]

        if field in observation_map:
            raise ValueError("Duplicate profile observation")

        observation_map[field] = observation

    # 2. Check required reads for each candidate.
    for candidate in results:
        if candidate["status"] != "profile_candidate":
            continue

        required_reads = plan_profile_reads([candidate])

        for request in required_reads:
            field = request["field"]
            observation = observation_map.get(field)

            reason = None

            if observation is None:
                reason = "required_profile_read_missing"

            elif observation["status"] not in {
                "available", "missing",
            }:
                reason = "required_profile_read_unavailable"

            elif observation.get("source") != "profile_db":
                reason = "untrusted_profile_read_source"

            if reason is not None:
                candidate["status"] = "needs_clarification"
                candidate["reason"] = reason
                break

    return results
