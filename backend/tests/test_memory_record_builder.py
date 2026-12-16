from copy import deepcopy

import pytest

from agent.memory.memory_record_builder import (
    build_memory_records,
    extract_recommendations,
)


def card():
    return {
        "ref": {
            "candidate_id": "product_01",
            "source_task_id": "task_01",
            "source_run_id": "run_01",
        },
        "scenario_id": None,
        "agent": "product",
        "name": "테스트 적금",
        "institution_name": "테스트 은행",
        "category": "savings",
        "eligibility": {"status": "needs_check"},
        "availability": "active",
        "as_of": "2026-12-15",
        "summary_reason": "저축 기간에 맞는 후보",
        "evidence_refs": ["evidence_01"],
        "selected_for_answer": True,
    }


def request():
    return {
        "operation": "record_memory",
        "event_id": "event_01",
        "consultation_id": "consultation_01",
        "turn_id": "turn_01",
        "event_type": "consultation_completed",
        "response_status": "completed",
        "final_advice": {
            "advice_id": "advice_01",
            "summary": "저축 상담 결과입니다.",
            "validation": "passed",
        },
    }


def response():
    return {
        "advice_id": "advice_01",
        "answer": "저축 상담 결과입니다.",
        "summary": "저축 상담 결과입니다.",
        "candidate_cards": [card()],
        "warnings": ["최신 가입 조건 확인 필요"],
    }


def build(req=None, res=None, **kwargs):
    options = {
        "consultation_kind": "recommendation",
        "consultation_purpose": "적금 추천",
        "is_hypothetical": False,
    }
    options.update(kwargs)

    return build_memory_records(
        request() if req is None else req,
        response=response() if res is None else res,
        **options,
    )


def test_extract_selected_candidate():
    result = extract_recommendations(response())

    assert len(result) == 1
    assert result[0]["candidate_id"] == "product_01"
    assert result[0]["eligibility_status"] == "needs_check"


@pytest.mark.parametrize("field,value", [
    ("selected_for_answer", False),
    ("selected_for_answer", None),
    ("scenario_id", "scenario_01"),
    ("agent", "fund"),
    ("availability", "expired"),
    ("eligibility", {"status": "ineligible"}),
    ("eligibility", None),
    ("name", ""),
    ("ref", {}),
    ("evidence_refs", []),
    ("evidence_refs", [""]),
])
def test_invalid_candidate_excluded(field, value):
    res = response()
    res["candidate_cards"][0][field] = value

    assert extract_recommendations(res) == []


def test_duplicate_candidate_identity_excluded():
    res = response()
    res["candidate_cards"].append(card())

    assert extract_recommendations(res) == []


def test_build_summary_and_recommendation():
    records = build()

    assert [r["memory_type"] for r in records] == [
        "consultation_summary",
        "recommendation",
    ]


def test_record_identity_and_origin():
    for record in build():
        assert record["consultation_id"] == "consultation_01"
        assert record["event_id"] == "event_01"
        assert record["source_ref"] == "advice_01"
        assert record["metadata"]["turn_id"] == "turn_01"
        assert record["metadata"]["origin"] == (
            "finpath_consultation_memory_v1"
        )


def test_recommendation_not_actual_contract():
    record = build()[1]

    assert "실제 가입" in record["content"]
    assert "최신 조건" in record["content"]


def test_summary_includes_warnings():
    assert "최신 가입 조건 확인 필요" in build()[0]["content"]


def test_no_candidates_summary_only():
    res = response()
    res["candidate_cards"] = []

    assert [r["memory_type"] for r in build(res=res)] == [
        "consultation_summary",
    ]


def test_financial_planning_summary_only():
    assert [r["memory_type"] for r in build(
        consultation_kind="financial_planning"
    )] == ["consultation_summary"]


@pytest.mark.parametrize("kind", [
    "general",
    "information_lookup",
    "unknown",
])
def test_non_consultation_skipped(kind):
    assert build(consultation_kind=kind) == []


def test_hypothetical_skipped():
    assert build(is_hypothetical=True) == []


def test_unvalidated_advice_skipped():
    req = request()
    req["final_advice"]["validation"] = "pending"

    assert build(req=req) == []


def test_partial_response_supported():
    req = request()
    req["response_status"] = "partial"

    assert len(build(req=req)) == 2


def test_mismatched_advice_id_skipped():
    res = response()
    res["advice_id"] = "different_advice"

    assert build(res=res) == []


def test_mismatched_summary_skipped():
    res = response()
    res["summary"] = "다른 상담 결과"

    assert build(res=res) == []


def test_empty_answer_skipped():
    res = response()
    res["answer"] = ""

    assert build(res=res) == []


def test_no_raw_private_fields_copied():
    res = response()
    res["candidate_cards"][0]["private_profile"] = {
        "income": 3000000,
    }

    record = build(res=res)[1]

    assert "private_profile" not in (
        record["metadata"]["recommendations"][0]
    )


def test_input_not_mutated():
    req = request()
    res = response()
    before = deepcopy((req, res))

    build(req=req, res=res)

    assert (req, res) == before


def test_decision_requires_separate_adapter():
    req = request()
    req["event_type"] = "user_decision"
    req["user_decision"] = {
        "decision": "selected",
        "target_ref": "product_01",
    }

    assert build(req=req) == []
