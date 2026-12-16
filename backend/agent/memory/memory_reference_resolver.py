import re
import unicodedata


def normalize_name(value):
    if not isinstance(value, str):
        return ""

    value = unicodedata.normalize("NFKC", value)

    return re.sub(
        r"\s+", "", value
    ).casefold()


def unresolved():
    return {
        "reference_status": "unresolved",
        "reference_summary": "",
    }


def resolve_memory_reference(reference, memories):
    """Resolve an explicitly named historical recommendation."""

    normalized = normalize_name(reference)

    if not normalized:
        return unresolved()

    if not isinstance(memories, list):
        raise ValueError("Invalid memories")

    matches = {}

    for memory in memories:
        if memory.get("memory_type") != "recommendation":
            continue

        metadata = memory.get("metadata")

        if not isinstance(metadata, dict):
            continue

        recommendations = metadata.get(
            "recommendations", []
        )

        if not isinstance(recommendations, list):
            continue

        for item in recommendations:
            if not isinstance(item, dict):
                continue

            candidate_id = item.get("candidate_id")
            name = item.get("name")
            institution = item.get("institution_name")
            source_ref = memory.get("source_ref")

            if not all(
                isinstance(value, str) and value.strip()
                for value in (
                    candidate_id,
                    name,
                    source_ref,
                )
            ):
                continue

            normalized_name = normalize_name(name)

            # Generic product categories are not identities.
            if normalized_name in {
                "적금", "예금", "대출", "정책",
                "상품", "금융상품",
            }:
                continue

            if len(normalized_name) < 4:
                continue

            if normalized_name not in normalized:
                continue

            key = (
                candidate_id,
                source_ref,
            )

            matches[key] = {
                "name": name,
                "institution_name": institution,
                "source_ref": source_ref,
            }

    # Multiple historical targets remain ambiguous.
    if len(matches) != 1:
        return unresolved()

    selected = next(iter(matches.values()))

    label = " ".join(
        value for value in (
            selected["institution_name"],
            selected["name"],
        )
        if isinstance(value, str) and value.strip()
    )

    return {
        "reference_status": "resolved",
        "reference_summary": (
            f"과거 추천 기록에서 확인된 대상: {label}. "
            "현재 가입 조건 및 금리는 재확인이 필요합니다."
        )[:1000],
    }


def resolve_latest_reference(strategy, memories):
    """Resolve a category-filtered latest historical record."""

    from datetime import datetime

    if not strategy or not memories:
        return unresolved()

    def event_time(memory):
        metadata = memory.get("metadata") or {}
        value = metadata.get("event_at")

        if not isinstance(value, str):
            raise ValueError("Missing event time")

        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            raise ValueError("Missing timezone")

        return parsed

    kind = strategy.get("kind")
    candidates = []

    for memory in memories:
        metadata = memory.get("metadata")

        if not isinstance(metadata, dict):
            continue

        if kind == "latest_recommendation":
            if memory.get("memory_type") != "recommendation":
                continue

            category = strategy["recommendation_category"]
            agent = (
                "policy" if category == "youth_policy"
                else "product"
            )

            rows = metadata.get("recommendations")

            if not isinstance(rows, list):
                continue

            selected = [
                row for row in rows
                if isinstance(row, dict)
                and row.get("category") == category
                and row.get("agent") == agent
            ]

            if selected:
                candidates.append((memory, selected))

        elif kind == "latest_decision":
            if (
                memory.get("memory_type") == "user_decision"
                and metadata.get("decision") == strategy["decision"]
            ):
                candidates.append((memory, []))

    if not candidates:
        return unresolved()

    try:
        candidates.sort(
            key=lambda item: event_time(item[0]),
            reverse=True,
        )

        if (
            len(candidates) > 1
            and event_time(candidates[0][0])
            == event_time(candidates[1][0])
        ):
            return unresolved()

    except (ValueError, TypeError):
        return unresolved()

    memory, selected = candidates[0]

    if not memory.get("source_ref"):
        return unresolved()

    if kind == "latest_recommendation":
        labels = []

        for row in selected:
            name = row.get("name")
            candidate_id = row.get("candidate_id")

            if not all(
                isinstance(value, str) and value.strip()
                for value in (name, candidate_id)
            ):
                return unresolved()

            label = " ".join(
                value for value in (
                    row.get("institution_name"),
                    name,
                )
                if isinstance(value, str) and value.strip()
            )

            labels.append(label)

        if len(labels) != len(set(labels)):
            return unresolved()

        summary = (
            "최근 관련 추천 기록: "
            + ", ".join(labels)
            + ". 현재 금리와 가입 조건은 재확인이 필요합니다."
        )

    elif kind == "latest_decision":
        metadata = memory["metadata"]
        name = metadata.get("target_name")

        if (
            not isinstance(name, str)
            or not name.strip()
            or not memory.get("target_ref")
        ):
            return unresolved()

        labels = {
            "accepted": "가입하기로 결정",
            "rejected": "가입하지 않기로 결정",
            "deferred": "가입 결정 보류",
        }

        summary = (
            f"과거 사용자 결정: {name}, "
            f"{labels[strategy['decision']]}. "
            "현재 가입 상태나 추천 제외 조건을 의미하지 않습니다."
        )

    else:
        return unresolved()

    if len(summary) > 1000:
        return unresolved()

    return {
        "reference_status": "resolved",
        "reference_summary": summary,
    }
