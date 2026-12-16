import pytest

from agent.memory.memory_decision_builder import (
    build_user_decision_records,
)


def request(action="accepted"):
    return {
        "operation": "record_memory",
        "event_id": "event_02",
        "consultation_id": "consultation_01",
        "turn_id": "turn_02",
        "event_type": "user_decision",
        "user_decision": {
            "decision": action,
            "target_ref": "product_01",
            "reason": "가입 조건 확인",
        },
    }


def target():
    return {
        "candidate_id": "product_01",
        "name": "테스트 은행 적금",
        "source_ref": "advice_01",
    }


def build(req=None, **kwargs):
    return build_user_decision_records(
        request() if req is None else req,
        **{
            "consultation_kind": "recommendation",
            "is_hypothetical": False,
            "has_explicit_decision": True,
            "verified_target": target(),
            **kwargs,
        },
    )


@pytest.mark.parametrize("action", [
    "accepted",
    "rejected",
    "deferred",
    "enrolled",
])
def test_explicit_decision(action):
    records = build(request(action))

    assert len(records) == 1
    assert records[0]["memory_type"] == "user_decision"
    assert records[0]["metadata"]["decision"] == action
    assert records[0]["target_ref"] == "product_01"


def test_hypothetical_skipped():
    assert build(is_hypothetical=True) == []


def test_implicit_decision_skipped():
    assert build(has_explicit_decision=False) == []


@pytest.mark.parametrize("action", [
    "liked",
    "preferred",
    "unknown",
    "",
    None,
])
def test_invalid_decision(action):
    with pytest.raises(ValueError):
        build(request(action))


def test_target_mismatch():
    req = request()
    req["user_decision"]["target_ref"] = "other_product"

    with pytest.raises(ValueError):
        build(req)


def test_missing_verified_target():
    with pytest.raises(ValueError):
        build(verified_target=None)


def test_missing_target_name():
    verified = target()
    verified["name"] = ""

    with pytest.raises(ValueError):
        build(verified_target=verified)


def test_optional_reason():
    req = request()
    req["user_decision"].pop("reason")

    records = build(req)

    assert records[0]["metadata"]["reason"] is None


def test_reason_preserved():
    req = request("rejected")
    req["user_decision"]["reason"] = "카드 실적 조건"

    records = build(req)

    assert "카드 실적 조건" in records[0]["content"]


def test_reason_length():
    req = request()
    req["user_decision"]["reason"] = "a" * 1201

    with pytest.raises(ValueError):
        build(req)


def test_source_reference():
    record = build()[0]

    assert record["source_ref"] == "advice_01"
    assert record["event_id"] == "event_02"
    assert record["metadata"]["turn_id"] == "turn_02"


def test_user_reported_enrollment():
    record = build(request("enrolled"))[0]

    assert record["metadata"]["decision_source"] == (
        "user_reported"
    )

    assert "사용자가 진술" in record["content"]


def test_rejection_not_permanent_filter():
    record = build(request("rejected"))[0]

    assert "추천 제외 조건을 의미하지 않습니다" in (
        record["content"]
    )


def test_unknown_decision_fields():
    req = request()
    req["user_decision"]["user_id"] = "another_user"

    with pytest.raises(ValueError):
        build(req)
