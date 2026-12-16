import pytest

from agent.memory.memory_record_policy import (
    select_memory_types,
)


def request(
    event_type="consultation_completed",
    response_status="completed",
    validation="passed",
):
    return {
        "operation": "record_memory",
        "event_id": "event_01",
        "consultation_id": "consultation_01",
        "turn_id": "turn_01",
        "event_type": event_type,
        "response_status": response_status,
        "final_advice": {
            "advice_id": "advice_01",
            "summary": "상담 결과입니다.",
            "validation": validation,
        },
    }


def select(data=None, **kwargs):
    options = {
        "consultation_kind": "recommendation",
        "is_hypothetical": False,
        "has_verified_recommendations": True,
        "has_meaningful_summary": True,
        "has_explicit_decision": False,
    }

    options.update(kwargs)

    return select_memory_types(
        request() if data is None else data,
        **options,
    )


@pytest.mark.parametrize("status", [
    "completed",
    "partial",
])
def test_verified_recommendation(status):
    assert select(
        request(response_status=status)
    ) == [
        "consultation_summary",
        "recommendation",
    ]


def test_financial_planning():
    assert select(
        consultation_kind="financial_planning",
    ) == ["consultation_summary"]


@pytest.mark.parametrize("kind", [
    "information_lookup",
    "general",
    "unknown",
])
def test_non_consultation_skipped(kind):
    assert select(consultation_kind=kind) == []


@pytest.mark.parametrize("validation", [
    "pending",
    "rejected",
    "failed",
    None,
])
def test_unverified_advice_skipped(validation):
    assert select(
        request(validation=validation)
    ) == []


def test_hypothetical_skipped():
    assert select(is_hypothetical=True) == []


def test_no_verified_recommendations():
    assert select(
        has_verified_recommendations=False,
    ) == ["consultation_summary"]


def test_no_meaningful_summary():
    assert select(
        has_meaningful_summary=False,
    ) == ["recommendation"]


def test_no_meaningful_memory():
    assert select(
        has_verified_recommendations=False,
        has_meaningful_summary=False,
    ) == []


def test_progress_event_skipped():
    assert select(
        request(
            event_type="consultation_progress",
            response_status="waiting_for_user",
        )
    ) == []


def decision_request():
    data = request(event_type="user_decision")

    data["user_decision"] = {
        "decision": "rejected",
        "target_ref": "product_01",
    }

    return data


def test_explicit_decision():
    assert select(
        decision_request(),
        has_explicit_decision=True,
    ) == ["user_decision"]


def test_inferred_decision_skipped():
    assert select(
        decision_request(),
        has_explicit_decision=False,
    ) == []


def test_hypothetical_decision_skipped():
    assert select(
        decision_request(),
        has_explicit_decision=True,
        is_hypothetical=True,
    ) == []


def test_invalid_consultation_kind():
    with pytest.raises(ValueError):
        select(consultation_kind="invalid")


@pytest.mark.parametrize("field", [
    "is_hypothetical",
    "has_verified_recommendations",
    "has_meaningful_summary",
    "has_explicit_decision",
])
def test_invalid_flag(field):
    with pytest.raises(ValueError):
        select(**{field: "true"})


def test_invalid_request():
    with pytest.raises(ValueError):
        select({})
