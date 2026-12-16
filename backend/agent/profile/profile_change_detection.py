from copy import deepcopy
from typing import Any, Literal, NotRequired, TypedDict

from agent.profile.contracts import InformationResult
from agent.profile.information_resolution import (
    ResolvedCandidate,
    PROFILE_CANDIDATE_FIELDS,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.information_values import (
    validate_information_value,
)
from agent.profile.result_validation import (
    validate_information_result,
)
from agent.profile.information_conflict import same_value


ChangeAction = Literal[
    "create",
    "update",
    "unchanged",
    "blocked",
    "not_applicable",
]


class ProfileChangeDecision(TypedDict):
    field: str
    action: ChangeAction
    reason: str
    value: NotRequired[Any]
    previous_value: NotRequired[Any]


def detect_profile_change(
    candidate: ResolvedCandidate,
    existing: InformationResult | None,
) -> ProfileChangeDecision:
    """Compare a profile candidate with a trusted DB observation."""

    information = candidate["information"]

    field = resolve_information_field(
        information["field"]
    )["field"]

    def result(
        action: ChangeAction,
        reason: str,
        **values,
    ) -> ProfileChangeDecision:
        return {
            "field": field,
            "action": action,
            "reason": reason,
            **deepcopy(values),
        }

    # 1. Only permanent profile candidates are eligible.
    if candidate["status"] != "profile_candidate":
        return result(
            "not_applicable",
            "not_profile_candidate",
        )

    if field not in PROFILE_CANDIDATE_FIELDS:
        return result(
            "blocked",
            "unsupported_profile_field",
        )

    # 2. Recheck candidate context and scope.
    if (
        information["status"] != "extracted"
        or information["subject"] != "self"
        or information["context"] != "actual"
        or information["assertion"] != "statement"
    ):
        return result(
            "blocked",
            "invalid_candidate_context",
        )

    scope = information.get(
        "scope",
        {"scope_type": "global"},
    )

    if scope != {"scope_type": "global"}:
        return result(
            "blocked",
            "non_global_candidate",
        )

    # 3. Validate the new value.
    if "value" not in information:
        return result(
            "blocked",
            "candidate_value_missing",
        )

    value = information["value"]

    try:
        validate_information_value(field, value)
    except (ValueError, TypeError, KeyError):
        return result(
            "blocked",
            "invalid_candidate_value",
        )

    # 4. A missing observation is not a missing DB value.
    if existing is None:
        return result(
            "blocked",
            "profile_not_loaded",
        )

    try:
        validate_information_result(existing)
    except (ValueError, TypeError, KeyError):
        return result(
            "blocked",
            "invalid_profile_observation",
        )

    existing_field = resolve_information_field(
        existing["field"]
    )["field"]

    if existing_field != field:
        return result(
            "blocked",
            "profile_field_mismatch",
        )

    if existing["scope"] != {"scope_type": "global"}:
        return result(
            "blocked",
            "non_global_observation",
        )

    # 5. Failed or incomplete reads cannot authorize changes.
    if existing["status"] not in {"available", "missing"}:
        return result(
            "blocked",
            "profile_value_unavailable",
        )

    if existing.get("source") != "profile_db":
        return result(
            "blocked",
            "untrusted_profile_source",
        )

    # 6. Confirmed missing value.
    if existing["status"] == "missing":
        return result(
            "create",
            "new_profile_value",
            value=value,
            previous_value=None,
        )

    # 7. Compare with the existing value.
    previous_value = existing["value"]

    if same_value(previous_value, value):
        return result(
            "unchanged",
            "same_profile_value",
            value=value,
            previous_value=previous_value,
        )

    return result(
        "update",
        "changed_profile_value",
        value=value,
        previous_value=previous_value,
    )
