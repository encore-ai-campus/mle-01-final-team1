from agent.profile.contracts import InformationRequest
from agent.profile.information_resolution import (
    ResolvedCandidate,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.profile_save_safety import (
    apply_profile_save_safety,
    canonical_field,
)
from agent.profile.cross_field_validation import (
    SIDO,
    SIGUNGU,
    TOTAL_ASSETS,
    AVAILABLE_ASSETS,
    TOTAL_DEBT,
    MONTHLY_DEBT_PAYMENT,
)


DEPENDENCY_GROUPS = (
    (SIDO, SIGUNGU),
    (TOTAL_ASSETS, AVAILABLE_ASSETS),
    (TOTAL_DEBT, MONTHLY_DEBT_PAYMENT),
)


def plan_profile_reads(
    candidates: list[ResolvedCandidate],
) -> list[InformationRequest]:
    """Plan profile reads required before safe persistence."""

    safe_candidates = apply_profile_save_safety(candidates)
    fields = set()

    for candidate in safe_candidates:
        if candidate["status"] != "profile_candidate":
            continue

        field = canonical_field(candidate)
        resolved = resolve_information_field(field)

        if resolved["category"] != "profile":
            raise ValueError("Invalid profile candidate field")

        fields.add(field)

        for group in DEPENDENCY_GROUPS:
            if field in group:
                fields.update(group)

    return [
        {
            "field": field,
            "requirement": "required",
            "scope": {"scope_type": "global"},
            "purpose": "profile_save_validation",
        }
        for field in sorted(fields)
    ]
