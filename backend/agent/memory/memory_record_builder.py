from copy import deepcopy

from agent.memory.memory_record_policy import (
    MEMORY_ORIGIN,
    select_memory_types,
)
from agent.profile.contract_validation import (
    validate_record_memory_request,
)


def _text(value, limit=1200):
    if not isinstance(value, str):
        return None

    return value.strip()[:limit] or None


def _rows(value):
    if not isinstance(value, list):
        return []

    return [
        item for item in value
        if isinstance(item, dict)
    ]


def extract_recommendations(response: dict) -> list[dict]:
    """Extract selected, non-scenario public candidates."""

    if not isinstance(response, dict):
        raise ValueError("Invalid response")

    candidates = []

    for card in _rows(response.get("candidate_cards")):
        if card.get("selected_for_answer") is not True:
            continue

        if card.get("scenario_id") is not None:
            continue

        if card.get("agent") not in {"product", "policy"}:
            continue

        ref = card.get("ref")
        eligibility = card.get("eligibility")

        if not isinstance(ref, dict):
            continue

        if not isinstance(eligibility, dict):
            continue

        if eligibility.get("status") not in {
            "eligible", "needs_check",
        }:
            continue

        if card.get("availability") not in {
            "active", "unknown",
        }:
            continue

        identity = {
            key: _text(ref.get(key), 200)
            for key in (
                "candidate_id",
                "source_task_id",
                "source_run_id",
            )
        }

        name = _text(card.get("name"), 400)

        if not all(identity.values()) or not name:
            continue

        evidence = card.get("evidence_refs")

        if (
            not isinstance(evidence, list)
            or not evidence
            or not all(
                isinstance(item, str) and item.strip()
                for item in evidence
            )
        ):
            continue

        candidates.append({
            **identity,
            "name": name,
            "institution_name": _text(
                card.get("institution_name"), 400
            ),
            "agent": card["agent"],
            "category": _text(card.get("category"), 200),
            "eligibility_status": eligibility["status"],
            "availability": card["availability"],
            "as_of": _text(card.get("as_of"), 100),
            "summary_reason": _text(
                card.get("summary_reason")
            ),
            "evidence_refs": deepcopy(evidence),
        })

    def key(item):
        return (
            item["source_task_id"],
            item["source_run_id"],
            item["candidate_id"],
        )

    # Reject ambiguous duplicate identities.
    return [
        item for item in candidates
        if sum(
            key(other) == key(item)
            for other in candidates
        ) == 1
    ]


def _record(request, memory_type, content, source_ref,
            metadata, target_ref=None):
    return {
        "memory_type": memory_type,
        "consultation_id": request["consultation_id"],
        "event_id": request["event_id"],
        "content": content,
        "source_ref": source_ref,
        "target_ref": target_ref,
        "metadata": {
            **deepcopy(metadata),
            "origin": MEMORY_ORIGIN,
            "turn_id": request["turn_id"],
        },
    }


def build_memory_records(
    request: dict,
    *,
    response: dict,
    consultation_kind: str,
    consultation_purpose: str,
    is_hypothetical: bool,
) -> list[dict]:
    """Build bounded memory records from a verified response."""

    validate_record_memory_request(request)

    if not isinstance(response, dict):
        raise ValueError("Invalid response")

    purpose = _text(consultation_purpose)

    if not purpose:
        raise ValueError("Invalid consultation purpose")

    # Explicit decisions require a separate trusted event adapter.
    if request["event_type"] == "user_decision":
        return []

    advice = request.get("final_advice") or {}
    advice_id = _text(advice.get("advice_id"), 200)

    if (
        not advice_id
        or response.get("advice_id") != advice_id
        or not _text(response.get("answer"))
    ):
        return []

    summary = _text(advice.get("summary"))

    if summary != _text(response.get("summary")):
        return []

    recommendations = extract_recommendations(response)

    warnings = [
        value
        for item in response.get("warnings", [])
        if (value := _text(item, 500))
    ] if isinstance(response.get("warnings"), list) else []

    selected = select_memory_types(
        request,
        consultation_kind=consultation_kind,
        is_hypothetical=is_hypothetical,
        has_verified_recommendations=bool(recommendations),
        has_meaningful_summary=bool(summary),
        has_explicit_decision=False,
    )

    records = []

    if "consultation_summary" in selected:
        content = (
            f"상담 목적: {purpose}\n"
            f"상담 결과: {summary}"
        )

        if warnings:
            content += "\n주의사항: " + "; ".join(warnings[:8])

        records.append(_record(
            request,
            "consultation_summary",
            content,
            advice_id,
            {
                "consultation_purpose": purpose,
                "response_status": request["response_status"],
                "warnings": warnings[:8],
            },
        ))

    if "recommendation" in selected:
        lines = [
            f"이전 상담 목적: {purpose}",
            "이전 상담에서 안내한 상품 및 정책:",
        ]

        for item in recommendations:
            label = " ".join(
                value for value in (
                    item["institution_name"],
                    item["name"],
                ) if value
            )

            line = f"- {label}"

            if item["summary_reason"]:
                line += f": {item['summary_reason']}"

            if item["as_of"]:
                line += f" (기준일: {item['as_of']})"

            lines.append(line)

        lines.append(
            "과거 상담 결과이며 실제 가입, 보유 또는 수혜를 "
            "의미하지 않습니다. 최신 조건을 재확인해야 합니다."
        )

        records.append(_record(
            request,
            "recommendation",
            "\n".join(lines),
            advice_id,
            {
                "consultation_purpose": purpose,
                "response_status": request["response_status"],
                "recommendations": recommendations,
            },
        ))

    return records
