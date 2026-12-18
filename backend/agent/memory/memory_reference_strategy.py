from agent.contracts.historical_reference import (
    latest_recommendation_strategy,
)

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

    strategy = latest_recommendation_strategy(reference)
    if strategy:
        return strategy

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
