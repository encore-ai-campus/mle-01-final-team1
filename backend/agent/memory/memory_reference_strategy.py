import re

from agent.memory.memory_reference_resolver import (
    normalize_name,
)


CATEGORY_LABELS = {
    "적금": "savings",
    "예금": "deposit",
    "대출": "loan",
    "청년정책": "youth_policy",
    "정책": "youth_policy",
}


def select_reference_strategy(reference):
    """Select a conservative historical lookup strategy."""

    text = normalize_name(reference)

    if not text:
        return {}

    # Do not resolve exclusions or corrections as targets.
    if re.search(
        r"말고|아니라|제외|취소|정정",
        text,
    ):
        return {}

    # Only recognize explicit generic historical references.
    recommendation = re.fullmatch(
        r"(?:지난번에?|저번에?|이전에?|전에|최근에?)"
        r"(?:추천해준|추천했던|추천한|안내한|추천받은|추천받았던)?"
        r"(적금|예금|대출|청년정책|정책)"
        r"(?:상품)?(?:이|은|는|을|를)?"
        r"(?:알려줘|다시알려줘|과비교|와비교|과비교해줘|와비교해줘|뭐였지|뭐였어|뭐였나요)?[?!.]*",
        text,
    )

    if recommendation:
        return {
            "kind": "latest_recommendation",
            "recommendation_category": CATEGORY_LABELS[
                recommendation.group(1)
            ],
            "memory_types": ["recommendation"],
            "latest": True,
        }

    decisions = (
        (
            r"가입하지않기로(?:결정)?한상품",
            "rejected",
        ),
        (
            r"가입하기로(?:결정)?한상품",
            "accepted",
        ),
        (
            r"가입(?:결정을|을)?보류한상품",
            "deferred",
        ),
    )

    for pattern, decision in decisions:
        if re.fullmatch(
            rf"(?:지난번|저번|이전에|전에)?{pattern}"
            r"(?:알려줘|다시알려줘)?",
            text,
        ):
            return {
                "kind": "latest_decision",
                "decision": decision,
                "memory_types": ["user_decision"],
                "latest": True,
            }

    return {}
