from copy import deepcopy
from uuid import NAMESPACE_URL, uuid5

from agent.memory.memory_record_policy import (
    CONSULTATION_KINDS,
)
from agent.profile.contract_validation import (
    validate_record_memory_request,
)


def _require_text(value, field):
    if (
        not isinstance(value, str)
        or not value.strip()
        or "\x00" in value
    ):
        raise ValueError(f"Invalid {field}")

    return value


def build_consultation_event_id(
    consultation_id,
    turn_id,
):
    """Generate a stable event ID for the same consultation turn."""

    import json

    consultation_id = _require_text(
        consultation_id, "consultation_id"
    )

    turn_id = _require_text(
        turn_id, "turn_id"
    )

    identity = json.dumps(
        [
            "consultation_completed",
            consultation_id,
            turn_id,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )

    return "memory_event_" + uuid5(
        NAMESPACE_URL,
        identity,
    ).hex


def build_consultation_record_request(
    result,
    response,
    *,
    consultation_kind,
    consultation_purpose,
    is_hypothetical,
):
    """Build a memory request from a verified consultation result."""

    if not isinstance(result, dict):
        raise ValueError("Invalid consultation result")

    if not isinstance(response, dict):
        raise ValueError("Invalid consultation response")

    if consultation_kind not in CONSULTATION_KINDS:
        raise ValueError("Invalid consultation kind")

    if type(is_hypothetical) is not bool:
        raise ValueError("Unknown hypothetical status")

    # Never persist hypothetical consultations.
    if is_hypothetical:
        return None

    # Only meaningful financial consultations are eligible.
    if consultation_kind not in {
        "recommendation",
        "financial_planning",
    }:
        return None

    purpose = _require_text(
        consultation_purpose,
        "consultation_purpose",
    )

    report = result.get("workflow_report")

    if not isinstance(report, dict):
        return None

    status = report.get("status")

    if status not in {"completed", "partial"}:
        return None

    advice = result.get("final_advice")

    if not isinstance(advice, dict):
        return None

    if advice.get("validation") != "passed":
        return None

    advice_id = _require_text(
        advice.get("advice_id"),
        "advice_id",
    )

    if response.get("advice_id") != advice_id:
        return None

    answer = response.get("answer")

    if not isinstance(answer, str) or not answer.strip():
        return None

    summary = advice.get("summary")

    if (
        not isinstance(summary, str)
        or not summary.strip()
        or response.get("summary") != summary
    ):
        return None

    consultation_id = _require_text(
        result.get("consultation_id"),
        "consultation_id",
    )

    turn_id = _require_text(
        result.get("turn_id"),
        "turn_id",
    )

    request = {
        "operation": "record_memory",
        "event_id": build_consultation_event_id(
            consultation_id,
            turn_id,
        ),
        "consultation_id": consultation_id,
        "turn_id": turn_id,
        "event_type": "consultation_completed",
        "response_status": status,
        "final_advice": deepcopy(advice),
    }

    validate_record_memory_request(request)

    return {
        "request": request,
        "response": deepcopy(response),
        "consultation_kind": consultation_kind,
        "consultation_purpose": purpose,
        "is_hypothetical": is_hypothetical,
    }


MEMORY_CANDIDATE_FIELDS = frozenset({
    "consultation_kind",
    "consultation_purpose",
    "is_hypothetical",
})


def build_record_from_memory_candidates(
    result,
    response,
):
    """Build a record request from Supervisor-owned memory metadata."""

    if not isinstance(result, dict):
        raise ValueError("Invalid consultation result")

    if not isinstance(response, dict):
        raise ValueError("Invalid consultation response")

    candidates = result.get("memory_candidates")

    # Missing candidates mean memory storage is not authorized.
    if not isinstance(candidates, list) or not candidates:
        return None

    # Until multi-candidate semantics are defined,
    # accept only one unambiguous consultation candidate.
    if len(candidates) != 1:
        return None

    candidate = candidates[0]

    if not isinstance(candidate, dict):
        return None

    if set(candidate) != MEMORY_CANDIDATE_FIELDS:
        return None

    kind = candidate["consultation_kind"]
    purpose = candidate["consultation_purpose"]
    hypothetical = candidate["is_hypothetical"]

    if (
        not isinstance(kind, str)
        or kind not in CONSULTATION_KINDS
    ):
        return None

    if (
        not isinstance(purpose, str)
        or not purpose.strip()
        or "\x00" in purpose
        or len(purpose) > 1200
    ):
        return None

    if type(hypothetical) is not bool:
        return None

    if hypothetical:
        return None

    # The candidate purpose must match the current intent.
    intent = result.get("intent")

    if not isinstance(intent, dict):
        return None

    current_purpose = intent.get("purpose")

    if (
        not isinstance(current_purpose, str)
        or current_purpose.strip() != purpose.strip()
    ):
        return None

    return build_consultation_record_request(
        result,
        response,
        consultation_kind=kind,
        consultation_purpose=purpose,
        is_hypothetical=hypothetical,
    )
