from copy import deepcopy

import pytest

from agent.memory.consultation_record_adapter import (
    build_record_from_memory_candidates,
)


def candidate(**kwargs):
    return {
        "consultation_kind": "recommendation",
        "consultation_purpose": "적금 추천",
        "is_hypothetical": False,
        **kwargs,
    }


def consultation():
    return {
        "consultation_id": "consultation_01",
        "turn_id": "turn_01",
        "intent": {
            "purpose": "적금 추천",
        },
        "memory_candidates": [
            candidate(),
        ],
        "workflow_report": {
            "status": "completed",
        },
        "final_advice": {
            "advice_id": "advice_01",
            "validation": "passed",
            "summary": "적금 추천 상담",
        },
    }


def response():
    return {
        "advice_id": "advice_01",
        "answer": "적금 상품을 추천합니다.",
        "summary": "적금 추천 상담",
        "candidate_cards": [],
    }


def build(result):
    return build_record_from_memory_candidates(
        result,
        response(),
    )


def test_valid_candidate():
    data = build(consultation())

    assert data["consultation_kind"] == "recommendation"
    assert data["consultation_purpose"] == "적금 추천"
    assert data["is_hypothetical"] is False
    assert data["request"]["event_type"] == (
        "consultation_completed"
    )


def test_missing_candidates():
    result = consultation()
    result.pop("memory_candidates")

    assert build(result) is None


@pytest.mark.parametrize("value", [
    [],
    None,
    {},
    "invalid",
    [None],
    ["invalid"],
])
def test_invalid_candidates(value):
    result = consultation()
    result["memory_candidates"] = value

    assert build(result) is None


@pytest.mark.parametrize("field", [
    "consultation_kind",
    "consultation_purpose",
    "is_hypothetical",
])
def test_missing_candidate_field(field):
    result = consultation()
    result["memory_candidates"][0].pop(field)

    assert build(result) is None


def test_unknown_candidate_field():
    result = consultation()
    result["memory_candidates"][0]["user_id"] = (
        "untrusted_user"
    )

    assert build(result) is None


@pytest.mark.parametrize("kind", [
    "general",
    "information_lookup",
    "unknown",
    "invalid",
    None,
    [],
])
def test_non_recordable_kind(kind):
    result = consultation()
    result["memory_candidates"] = [
        candidate(consultation_kind=kind)
    ]

    assert build(result) is None


def test_financial_planning():
    result = consultation()
    result["memory_candidates"] = [
        candidate(
            consultation_kind="financial_planning"
        )
    ]

    assert build(result) is not None


@pytest.mark.parametrize("value", [
    True,
    None,
    "false",
    0,
    1,
])
def test_hypothetical_or_unknown(value):
    result = consultation()
    result["memory_candidates"] = [
        candidate(is_hypothetical=value)
    ]

    assert build(result) is None


@pytest.mark.parametrize("purpose", [
    "",
    " ",
    None,
    123,
    "x" * 1201,
    "invalid\x00purpose",
])
def test_invalid_purpose(purpose):
    result = consultation()
    result["memory_candidates"] = [
        candidate(consultation_purpose=purpose)
    ]

    assert build(result) is None


def test_missing_intent():
    result = consultation()
    result.pop("intent")

    assert build(result) is None


def test_stale_candidate_purpose():
    result = consultation()
    result["intent"]["purpose"] = "대출 상담"

    assert build(result) is None


def test_multiple_candidates():
    result = consultation()
    result["memory_candidates"] = [
        candidate(),
        candidate(),
    ]

    assert build(result) is None


def test_conflicting_candidates():
    result = consultation()
    result["memory_candidates"] = [
        candidate(),
        candidate(is_hypothetical=True),
    ]

    assert build(result) is None


def test_waiting_for_user():
    result = consultation()
    result["workflow_report"]["status"] = (
        "waiting_for_user"
    )

    assert build(result) is None


def test_failed_consultation():
    result = consultation()
    result["workflow_report"]["status"] = "failed"

    assert build(result) is None


def test_unverified_advice():
    result = consultation()
    result["final_advice"]["validation"] = "pending"

    assert build(result) is None


def test_partial_consultation():
    result = consultation()
    result["workflow_report"]["status"] = "partial"

    data = build(result)

    assert data["request"]["response_status"] == "partial"


def test_stable_event_id():
    result = consultation()

    first = build(result)
    second = build(result)

    assert first["request"]["event_id"] == (
        second["request"]["event_id"]
    )


def test_input_not_mutated():
    result = consultation()
    original = deepcopy(result)

    data = build(result)
    data["request"]["final_advice"]["summary"] = "changed"

    assert result == original
