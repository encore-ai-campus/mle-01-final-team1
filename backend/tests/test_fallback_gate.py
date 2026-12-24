from copy import deepcopy
import logging
from unittest.mock import Mock, patch

import pytest

from agent.profile.fallback_gate import fallback_skip_reason
from agent.profile.extraction_pipeline import run_extraction_pipeline
from agent.profile.information_extraction import extract_rule_information


SAFE_REQUESTS = [
    ("안녕하세요!", "greeting"),
    ("지난번 예금 추천 내역을 보여 주세요.", "history_request"),
    ("과거 저축 상담 기록을 알려 주세요.", "history_request"),
    ("예전에 검토한 적금 상담 내용을 참고해줘.", "history_request"),
    ("기존 대출 상담을 계속 진행해 주세요.", "history_request"),
    ("지금 진행 중인 적금 상담을 이어서 검토해줘.", "history_request"),
    ("금융 상품을 좀 추천해 주세요.", "recommendation_request"),
    ("적금 추천해줘", "recommendation_request"),
    ("제 프로필 정보를 조회해 주세요.", "profile_query"),
    ("저장된 정보를 알려줘", "profile_query"),
]

UNCERTAIN_REQUESTS = [
    "저는 스물일곱 살쯤이에요.",
    "저는 27살이고 취업 준비를 하고 있어요.",
    "월급은 320만 원입니다.",
    "저는 스물일곱 살이고 동생은 25살이에요.",
    "지금은 취준생이고 직장인이 된다면 월 80만 원을 저축할게요.",
    "이전 적금 추천을 보여줘. 이번에 부산으로 이사했어.",
    "저는 27살이 아니라 스물여덟 살이에요.",
    "스물일곱 살이 아니라 스물여덟 살이에요.",
    "안녕하세요. 요즘 혼자 살게 됐어요.",
    "예금 추천해줘, 주머니 사정이 예전과 달라졌어.",
    "추천해줘", "내 상황이면 어떤 게 괜찮을까?", "", "   ",
    "상담을 이어가고 싶은데 일자리가 없어졌어.",
    "프로필 정보를 알려줘. 서울에 살지 않아.",
    "적금 말고 대출 추천해줘", "안녕하세요\u200b", "안녕하세요\x00",
    "a" * 257,
]


def classify(request):
    return {"classifications": [
        {"candidate_id": c["candidate_id"], "subject": "self",
         "context": "actual", "assertion": "statement"}
        for c in request["candidates"]
    ]}


def pipeline(text, fallback, **kwargs):
    return run_extraction_pipeline(
        text, turn_id="gate-test", fallback_model=fallback,
        classification_model=classify, **kwargs,
    )


@pytest.mark.parametrize("text,reason", SAFE_REQUESTS)
def test_skip_safe_requests_without_model_calls(text, reason, caplog):
    fallback = Mock(side_effect=AssertionError("must not call"))
    with caplog.at_level(logging.INFO, logger="agent.profile.extraction_pipeline"):
        result = pipeline(text, fallback)
    fallback.assert_not_called()
    assert result["fallback"] == {"status": "skipped", "candidates": []}
    assert result["processed_information"] == []
    assert f"reason={reason}" in caplog.text
    assert text not in caplog.text


@pytest.mark.parametrize("text", UNCERTAIN_REQUESTS)
def test_uncertain_input_keeps_fallback(text):
    # Empty text is rejected upstream; use a valid synthetic extraction to
    # exercise the gate itself for all strings, including invalid inputs.
    assert fallback_skip_reason(text, {"status": "completed", "information": []}) is None
    if text.strip():
        fallback = Mock(return_value={"candidates": []})
        pipeline(text, fallback)
        fallback.assert_called_once()


@pytest.mark.parametrize("text,reason", SAFE_REQUESTS)
@pytest.mark.parametrize("extra", [
    " 저는 스물여덟 살이에요.", " 지금은 무직이에요.",
    " 친구는 부산에 살아요.", " 월급이 삼백만 원이에요.",
    " 만약 직장인이라면요?", " 혼자 살지 않아요.",
])
def test_profile_clause_before_or_after_request_never_skips(text, reason, extra):
    empty = {"status": "completed", "information": []}
    assert fallback_skip_reason(text + extra, empty) is None
    assert fallback_skip_reason(extra + text, empty) is None


@pytest.mark.parametrize("state", [
    {"status": "failed", "information": [], "reason": "rule_extraction_failed"},
    {"status": "partial", "information": []},
    {"status": "completed", "information": [{"field": "basic_profile.age"}]},
    {"status": "completed", "information": [], "unresolved_candidates": [{"type": "income"}]},
])
def test_incomplete_or_nonempty_extraction_never_skips(state):
    original = deepcopy(state)
    assert fallback_skip_reason("안녕하세요", state) is None
    assert state == original


def test_failed_rule_result_keeps_recovery_path():
    failed = {"status": "failed", "information": [], "reason": "rule_extraction_failed"}
    fallback = Mock(return_value={"candidates": []})
    with patch("agent.profile.extraction_pipeline.extract_rule_information", return_value=failed):
        result = pipeline("안녕하세요", fallback)
    fallback.assert_called_once()
    assert result["extraction"]["status"] == "failed"


def test_ambiguous_income_preserves_income_exclusion():
    fallback = Mock(return_value={"candidates": []})
    result = pipeline("월급은 320만 원입니다.", fallback)
    request = fallback.call_args.args[0]
    assert request["unresolved_income_quotes"]
    assert "financial_profile.monthly_net_income_krw" not in request["allowed_fields"]
    assert "financial_profile.annual_gross_income_krw" not in request["allowed_fields"]
    assert result["extraction"]["unresolved_candidates"]


def test_existing_field_still_allows_second_value_and_keeps_allowed_fields():
    text = "저는 27살이고 동생은 스물다섯 살이에요."
    fallback = Mock(return_value={"candidates": [
        {"field": "basic_profile.age", "raw_value": 25, "quote": "스물다섯 살"}
    ]})
    result = pipeline(text, fallback, allowed_fields=["age"])
    assert fallback.call_args.args[0]["allowed_fields"] == ["basic_profile.age"]
    assert {x["raw_value"] for x in result["extraction"]["information"]} == {27, 25}


def test_invalid_allowed_field_still_rejected_on_skip_path():
    fallback = Mock()
    with pytest.raises(ValueError):
        pipeline("안녕하세요", fallback, allowed_fields=["unknown_field"])
    fallback.assert_not_called()


def test_gate_does_not_mutate_real_extraction():
    extraction = extract_rule_information("예금 추천해줘", turn_id="gate-test")
    original = deepcopy(extraction)
    assert fallback_skip_reason("예금 추천해줘", extraction) == "recommendation_request"
    assert extraction == original


@pytest.mark.parametrize("subject,context,assertion", [
    ("self", "actual", "statement"),
    ("other", "actual", "statement"),
    ("self", "hypothetical", "statement"),
    ("self", "actual", "correction"),
    ("self", "actual", "negation"),
])
def test_supplemental_classification_and_evidence_are_unchanged(subject, context, assertion):
    text = "저는 27살이고 동생은 스물다섯 살이에요."
    candidate = {"field": "basic_profile.age", "raw_value": 25, "quote": "스물다섯 살"}
    def classifier(request):
        return {"classifications": [
            {"candidate_id": c["candidate_id"], "subject": subject,
             "context": context, "assertion": assertion}
            for c in request["candidates"]
        ]}
    def run():
        return run_extraction_pipeline(
            text, turn_id="gate-test", classification_model=classifier,
            fallback_model=Mock(return_value={"candidates": [candidate]}),
        )
    enabled = run()
    with patch("agent.profile.extraction_pipeline.fallback_skip_reason", return_value=None):
        baseline = run()
    assert enabled == baseline
    assert len(enabled["processed_information"]) == 2


def test_rule_exception_is_not_swallowed():
    fallback = Mock()
    with patch("agent.profile.extraction_pipeline.extract_rule_information", side_effect=RuntimeError("rule failure")):
        with pytest.raises(RuntimeError, match="rule failure"):
            pipeline("안녕하세요", fallback)
    fallback.assert_not_called()
