from copy import deepcopy
import re

from agent.profile.contract_validation import ProfileContractError
from agent.profile.result_validation import (
    information_key,
    validate_pending_question,
    validate_information_result,
)
from agent.profile.information_fields import resolve_information_field


DECLINED_REPLIES = frozenset({
    "건너뛰기",
    "건너뛸게요",
    "답변하지 않을게요",
    "답변하고 싶지 않아요",
    "알려주고 싶지 않아요",
    "말하고 싶지 않아요",
    "공개하고 싶지 않아요",
    "비공개할게요",
    "답변을 거부합니다",
    "알려드리고 싶지 않습니다",
})

UNKNOWN_REPLIES = frozenset({
    "모름",
    "모르겠어요",
    "모르겠습니다",
    "모르겠어",
    "잘 모르겠어요",
    "잘 모르겠습니다",
    "미정",
    "아직 미정이에요",
    "아직 정하지 않았어요",
    "아직 결정하지 않았어요",
})


def classify_unavailable_reply(text: str) -> str | None:
    """Recognize only explicit, complete unavailable replies."""

    if not isinstance(text, str):
        return None

    normalized = re.sub(
        r"\s+", " ", text.strip()
    ).rstrip(".!?。！？").strip()

    if normalized in DECLINED_REPLIES:
        return "declined"

    if normalized in UNKNOWN_REPLIES:
        return "missing"

    return None


def resolve_unavailable_reply(
    question_bindings: dict[str, dict],
    pending_question_ids: list[str],
    text: str,
    *,
    question_id: str | None = None,
) -> dict:
    """Bind an unavailable reply to one verified pending question."""

    if not isinstance(question_bindings, dict):
        raise ProfileContractError("Invalid question bindings")

    if not isinstance(pending_question_ids, list):
        raise ProfileContractError("Invalid pending question IDs")

    seen_ids = set()
    seen_keys = set()

    for qid in pending_question_ids:
        if not isinstance(qid, str) or not qid.strip():
            raise ProfileContractError("Invalid pending question ID")

        if qid in seen_ids or qid not in question_bindings:
            raise ProfileContractError("Invalid pending question binding")

        seen_ids.add(qid)

        binding = question_bindings[qid]
        validate_pending_question(binding)

        key = information_key(binding)

        if key in seen_keys:
            raise ProfileContractError("Duplicate pending information")

        seen_keys.add(key)

    if question_id is not None:
        if not isinstance(question_id, str):
            raise ProfileContractError("Invalid question ID")

        if question_id not in seen_ids:
            raise ProfileContractError("Unknown or stale question ID")

    status = classify_unavailable_reply(text)

    empty = {
        "observations": [],
        "handled_question_ids": [],
        "deferred_question_ids": [],
    }

    if status is None:
        return empty

    if question_id is None:
        if len(pending_question_ids) != 1:
            return empty

        question_id = pending_question_ids[0]

    binding = question_bindings[question_id]
    scope = deepcopy(binding["scope"])

    observation = {
        "field": resolve_information_field(
            binding["field"]
        )["field"],
        "scope": scope,
        "status": status,
        "source": (
            "temporary_scenario"
            if scope["scope_type"] == "scenario"
            else "user_input"
        ),
        "reason": (
            "user_declined"
            if status == "declined"
            else "user_does_not_know"
        ),
    }

    validate_information_result(observation)

    return {
        "observations": [observation],
        "handled_question_ids": [question_id],
        "deferred_question_ids": (
            [question_id] if status == "missing" else []
        ),
    }
