"""Regression coverage for form submissions and approved reference boundaries."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agent.consultation import clarification
from agent.node_agents.final_advice_agent.tools.metric_display import render_metric
from agent.node_agents.final_advice_agent.tools.reference_forms import TOKEN
from agent.node_agents.final_advice_agent.tools.text_display import render_reference_text


def intake(text, explicit):
    question = {"id": "q", "fields": ["term_months"], "question": "가입 기간",
                "target": "supervisor", "status": "pending"}
    return clarification.resolve_intake([question], {"guided_kind": "savings", "facts": {}},
                                        text, "t", explicit=explicit)


def test_form_only_skips_model_and_preserves_term(monkeypatch):
    model = Mock(return_value={})
    monkeypatch.setattr(clarification, "model_quotes", model)
    answers = {"q": {"term_months": 24}}
    assert intake(" 추가 정보를 입력했습니다. ", answers) == (answers, {})
    model.assert_not_called()
    with pytest.raises(clarification.ClarificationInputError) as error:
        intake("추가 정보를 입력했습니다. 기간은 3년입니다.", answers)
    assert error.value.code == "CONFLICTING_ANSWERS"


def test_free_text_with_form_still_checks_semantic_conflict(monkeypatch):
    model = Mock(return_value={("q", "term_months"): (36, "서른여섯 달")})
    monkeypatch.setattr(clarification, "model_quotes", model)
    with pytest.raises(clarification.ClarificationInputError) as error:
        intake("서른여섯 달로 부탁해요", {"q": {"term_months": 24}})
    assert error.value.code == "CONFLICTING_ANSWERS"
    model.assert_called_once()


def display(text, item):
    def number(value, unit):
        return f"{value:,}" + unit

    resolved = SimpleNamespace(items={item["kind"] + "0001": item}, scenarios=[], question="")
    return render_reference_text(text, TOKEN, resolved, lambda r, k: r.items[k],
                                 lambda _: render_metric(item, number) if item["kind"] == "M"
                                 else item["context"]["display_text"], number)


def test_calculation_cadence_preserves_origin_and_word_boundaries():
    item = {"kind": "I", "context": {"source": "calculation_input", "role": "money",
            "field": "monthly_contribution_krw", "label": "월 납입액",
            "literal": "200,000원", "display_text": "월 납입액 200,000원 (계산 입력)"}}
    assert display("월 [[I0001]]씩", item) == "월 납입액 200,000원 (계산 입력)씩"
    assert display("다음달부터 월 [[I0001]] 납입,", item) == "다음달부터 월 납입액 200,000원 (계산 입력),"
    assert display("이번 월 [[I0001]] 납입 방식", item).endswith("납입 방식")
    assert display("12월 [[I0001]]", item).startswith("12월 월 납입액")


def test_plan_preserves_amount_and_qualifier():
    item = {"kind": "M", "internal": {}, "payload": {"name": "emergency_reserve_krw",
            "value_kind": "planned", "value": 3000000, "unit": "원"}}
    assert display("비상금으로 [[M0001]]을 남기면", item) == "비상금 3,000,000원 (계획)을 남기면"
    assert display("생활비로 [[M0001]]", item).startswith("생활비로 비상금 ")


def test_product_metric_repeats_only_attached_label():
    item = {"kind": "M", "internal": {}, "payload": {"name": "monthly_limit_krw",
            "candidate_id": "c", "value": 300000, "unit": "원/월"}}
    assert display("[[M0001]] 월 한도가 맞습니다.", item) == "자료상 월 한도 300,000원/월이 맞습니다."
    assert display("[[M0001]] 월 한도 변경", item).endswith("월 한도 변경")
    item["payload"].update(name="term_months", value=24, unit="개월")
    assert display("[[M0001]] 기간의 적금", item) == "자료상 상품 기간 24개월의 적금"


@pytest.mark.parametrize("text", sorted(clarification.SYNTHETIC))
def test_only_exact_form_messages_skip_profile_fallback(text):
    from agent.profile.extraction_pipeline import run_extraction_pipeline

    fallback = Mock(return_value={"candidates": []})
    for message in (text, text + " 지금은 취업 준비 중이에요."):
        run_extraction_pipeline(message, turn_id="t", classification_model=Mock(),
                                fallback_model=fallback)
        if message == text:
            fallback.assert_not_called()
    fallback.assert_called_once()


def test_calculation_period_retains_value_and_provenance():
    item = {"kind": "I", "context": {"source": "calculation_input", "role": "period",
            "field": "term_months", "label": "계산 기간", "literal": "24개월",
            "display_text": "계산 기간 24개월 (계산 입력)"}}
    assert display("[[I0001]] 기간으로 했습니다.", item) == "계산 기간 24개월 (계산 입력)로 했습니다."



@pytest.mark.parametrize("prefix,name,unit,value,expected", [
    ("월 ", "monthly_contribution_krw", "원/월", 300000, "월 납입액 300,000원/월 (계획)씩"),
    ("12월 ", "monthly_contribution_krw", "원/월", 170000, "12월 월 납입액 170,000원/월 (계획)씩"),
    ("자료상 ", "term_months", "개월", 12, "자료상 상품 기간 12개월씩"),
    ("자료상 ", "monthly_limit_krw", "원/월", 300000, "자료상 월 한도 300,000원/월씩"),
])
def test_metric_prefix_preserves_native_labels(prefix, name, unit, value, expected):
    payload = {"name": name, "value": value, "unit": unit}
    if name == "monthly_contribution_krw":
        payload["value_kind"] = "planned"
    else:
        payload["candidate_id"] = "product"
    item = {"kind": "M", "internal": {}, "payload": payload}
    assert display(prefix + "[[M0001]]씩", item) == expected
