from .memory_record_policy import select_memory_types
from .memory_record_builder import _record
from .memory_record_validation import validate_memory_record


DECISION_LABELS = {
    "accepted": "가입하기로 결정함",
    "rejected": "가입하지 않기로 결정함",
    "deferred": "가입 결정을 보류함",
    "enrolled": "실제 가입했다고 사용자가 진술함",
}


def _require_text(value, field, limit):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or "\x00" in value
    ):
        raise ValueError(f"Invalid {field}")

    return value.strip()


def build_user_decision_records(
    request,
    *,
    consultation_kind,
    is_hypothetical,
    has_explicit_decision,
    verified_target,
):
    """Build a memory from a trusted explicit user decision."""

    selected = select_memory_types(
        request,
        consultation_kind=consultation_kind,
        is_hypothetical=is_hypothetical,
        has_verified_recommendations=False,
        has_meaningful_summary=False,
        has_explicit_decision=has_explicit_decision,
    )

    if "user_decision" not in selected:
        return []

    decision = request["user_decision"]

    if set(decision) - {
        "decision",
        "target_ref",
        "reason",
    }:
        raise ValueError("Unknown decision fields")

    action = decision.get("decision")

    if action not in DECISION_LABELS:
        raise ValueError("Invalid decision type")

    if not isinstance(verified_target, dict):
        raise ValueError("Verified target required")

    target_ref = _require_text(
        decision.get("target_ref"),
        "target_ref",
        200,
    )

    if target_ref != verified_target.get("candidate_id"):
        raise ValueError("Decision target mismatch")

    name = _require_text(
        verified_target.get("name"),
        "name",
        400,
    )

    source_ref = _require_text(
        verified_target.get("source_ref"),
        "source_ref",
        200,
    )

    reason = decision.get("reason")

    if reason is not None:
        reason = _require_text(reason, "reason", 1200)

    content = (
        f"대상: {name}\n"
        f"사용자 결정: {DECISION_LABELS[action]}"
    )

    if reason:
        content += f"\n결정 이유: {reason}"

    content += (
        "\n과거 상담에서 확인된 사용자 진술이며 "
        "현재 가입 상태나 추천 제외 조건을 의미하지 않습니다."
    )

    record = _record(
        request,
        "user_decision",
        content,
        source_ref,
        {
            "decision": action,
            "target_name": name,
            "reason": reason,
            "decision_source": "user_reported",
        },
        target_ref=target_ref,
    )

    validate_memory_record(record)

    return [record]
