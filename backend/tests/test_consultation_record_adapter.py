from copy import deepcopy

import pytest

from agent.memory.consultation_record_adapter import (
    build_consultation_event_id,
    build_consultation_record_request,
)


def consultation():
    return {
        "consultation_id": "consultation_01",
        "turn_id": "turn_01",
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


def build(result=None, public=None, **kwargs):
    return build_consultation_record_request(
        consultation() if result is None else result,
        response() if public is None else public,
        **{
            "consultation_kind": "recommendation",
            "consultation_purpose": "적금 추천",
            "is_hypothetical": False,
            **kwargs,
        },
    )


def test_completed_consultation():
    data = build()

    assert data["request"]["operation"] == "record_memory"
    assert data["request"]["event_type"] == (
        "consultation_completed"
    )
    assert data["request"]["response_status"] == "completed"
    assert data["request"]["consultation_id"] == (
        "consultation_01"
    )


def test_financial_planning():
    assert build(
        consultation_kind="financial_planning"
    ) is not None


def test_partial_consultation():
    result = consultation()
    result["workflow_report"]["status"] = "partial"

    data = build(result)

    assert data["request"]["response_status"] == "partial"


@pytest.mark.parametrize("kind", [
    "general",
    "information_lookup",
    "unknown",
])
def test_non_recordable_consultation(kind):
    assert build(consultation_kind=kind) is None


def test_hypothetical_consultation():
    assert build(is_hypothetical=True) is None


@pytest.mark.parametrize("value", [
    None,
    "false",
    0,
])
def test_unknown_hypothetical_status(value):
    with pytest.raises(ValueError):
        build(is_hypothetical=value)


@pytest.mark.parametrize("status", [
    "waiting_for_user",
    "failed",
    "planning",
    None,
])
def test_incomplete_consultation(status):
    result = consultation()
    result["workflow_report"]["status"] = status

    assert build(result) is None


@pytest.mark.parametrize("validation", [
    "pending",
    "rejected",
    "failed",
    None,
])
def test_unverified_advice(validation):
    result = consultation()
    result["final_advice"]["validation"] = validation

    assert build(result) is None


def test_advice_identity_mismatch():
    public = response()
    public["advice_id"] = "another_advice"

    assert build(public=public) is None


def test_summary_mismatch():
    public = response()
    public["summary"] = "다른 상담 결과"

    assert build(public=public) is None


def test_empty_answer():
    public = response()
    public["answer"] = ""

    assert build(public=public) is None


def test_missing_final_advice():
    result = consultation()
    result.pop("final_advice")

    assert build(result) is None


@pytest.mark.parametrize("field", [
    "consultation_id",
    "turn_id",
])
def test_invalid_identity(field):
    result = consultation()
    result[field] = ""

    with pytest.raises(ValueError):
        build(result)


def test_invalid_consultation_kind():
    with pytest.raises(ValueError):
        build(consultation_kind="invalid")


def test_invalid_consultation_purpose():
    with pytest.raises(ValueError):
        build(consultation_purpose="")


def test_stable_event_id():
    first = build()
    second = build()

    assert first["request"]["event_id"] == (
        second["request"]["event_id"]
    )


def test_different_turn_event_id():
    assert build_consultation_event_id("c1", "t1") != (
        build_consultation_event_id("c1", "t2")
    )


def test_different_consultation_event_id():
    assert build_consultation_event_id("c1", "t1") != (
        build_consultation_event_id("c2", "t1")
    )


def test_input_not_mutated():
    result = consultation()
    public = response()

    original_result = deepcopy(result)
    original_public = deepcopy(public)

    data = build(result, public)

    data["request"]["final_advice"]["summary"] = "changed"
    data["response"]["answer"] = "changed"

    assert result == original_result
    assert public == original_public
