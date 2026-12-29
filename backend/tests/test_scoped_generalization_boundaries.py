"""Ownership, generalization and follow-up tests with offline model responses."""
from unittest.mock import Mock

import pytest

from agent.consultation.clarification import resolve_intake, validate_model_quotes
from agent.profile.scoped_consultation_adapter import extract_scoped_consultation_information
from agent.profile.scoped_extraction import build_scoped_request, supplement_scoped_information
from tests.test_scoped_consultation_adapter import converted, objective, values
from tests.test_scoped_extraction import saving_request
from tests.test_template_scoped_inputs import DEPOSIT, SAVING, choose, run_graph, stored

S = "월 25만원으로 적금 추천과"
D = "별도 현금 700만원 중 비상금 200만원을 뺀 예금 추천"


@pytest.mark.parametrize("question", [f"{S} {D}. 둘 다 18개월로 해줘.", f"공통 기간은 18개월. {S} {D}"])
def test_common_term_survives_to_fund_without_shared_cash(question):
    result, payloads = run_graph(question, choose((SAVING, S), (DEPOSIT, D)))
    assert not result["pending_input"]
    assert result["final_advice"]["validation"] == "passed"
    assert len(payloads) == 6
    facts = stored(result)
    assert facts[SAVING] == {"monthly_contribution_krw": 250000, "term_months": 18}
    assert facts[DEPOSIT] == {"deposit_total_krw": 7000000, "emergency_reserve_krw": 2000000,
                              "deposit_principal_krw": 5000000, "term_months": 18}
    inputs = {e["tool"]: e["inputs"] for out in result["agent_results"].values()
              for e in (out["data"].get("calculation_evidence") or {}).values()}
    assert inputs["calculate_savings_maturity"]["term_months"] == 18
    assert inputs["calculate_deposit_maturity"]["term_months"] == 18
    assert inputs["calculate_deposit_maturity"]["principal_krw"] == 5000000


def pair(a, b, text):
    return dict(converted(), user_text=text, objectives=[objective(SAVING, a), objective(DEPOSIT, b)])


@pytest.mark.parametrize("tail", ["둘 다 18개월 이상", "둘 다 18개월 말고 12개월", "첫 상품만 18개월",
                                  "공통 예산은 30만원", "친구가 둘 다 18개월", "둘 다 약 18개월"])
def test_no_implicit_distribution(tail):
    rows = extract_scoped_consultation_information(pair(S, D, f"{S} {D}. {tail}"))
    assert all(row["field"] != "term_months" for row in rows)


def test_intersection_does_not_erase_independent_values():
    a, shared, b = "월 27만원씩 적금 ", "추천, ", "현금 600만원 예금"
    request = pair(a + shared, shared + b, a + shared + b)
    facts = values(extract_scoped_consultation_information(request))
    assert facts[SAVING, "monthly_contribution_krw"] == 270000
    assert facts[DEPOSIT, "deposit_total_krw"] == 6000000


def test_revision_does_not_erase_other_task():
    a = "월 27만원 말고 21만원 적금"
    b = "현금 600만원으로 12개월 예금"
    request = pair(a, b, a + ". " + b)
    facts = values(extract_scoped_consultation_information(request))
    assert facts[DEPOSIT, "term_months"] == 12
    assert (SAVING, "monthly_contribution_krw") not in facts


@pytest.mark.parametrize("phrase,months", [("열 여덟 달", 18), ("스무 달", 20), ("스물네 달", 24)])
def test_verbatim_phrase_and_word_period(phrase, months):
    text = f"적금은 {phrase} 동안, 매달 삼십만 원씩 가능해"
    request = saving_request(text)
    model = Mock(side_effect=lambda req: {"assignments": [
        {"id": slot["id"], "quote": phrase + " 동안" if slot["field"] == "term_months"
         else "매달 삼십만 원씩"} for slot in req["slots"]]})
    rows = supplement_scoped_information(request, [], model=model)
    assert {(r["quote"], r["value"]) for r in rows} == {(phrase, months), ("삼십만 원", 300000)}
    model.assert_called_once()


@pytest.mark.parametrize("phrase", ["삼십만원", "십만 원", "월 삼십만 원, 2년", "삼십만 원가량"])
def test_malformed_phrase_cannot_author_a_value(phrase):
    request = saving_request("적금 월 삼십만 원, 2년")
    model = lambda req: {"assignments": [{"id": req["slots"][0]["id"], "quote": phrase}]}
    assert supplement_scoped_information(request, [], model=model) == []


def test_approximation_is_local():
    req, _ = build_scoped_request(saving_request("매달 삼십만원 정도로 18개월간"), [])
    assert {slot["field"]: slot["expressions"] for slot in req["slots"]} == {
        "monthly_contribution_krw": ["삼십만원 정도"], "term_months": ["18개월"],
    }


def test_pending_correction_keeps_only_latest_term():
    q = {"id": "q", "target": "supervisor", "question": "기간과 금액",
         "fields": ["monthly_contribution_krw", "term_months"], "status": "pending"}
    text = "기간은 24개월이 아니라 18개월로 해줘"
    ctx = {"guided_kind": "savings", "facts": {}}
    assert resolve_intake([q], ctx, text, "t") == ({}, {"q": {"term_months": 18}})
    assert ctx["facts"]["term_months"]["quote"] == "18개월"


@pytest.mark.parametrize("text,quote,valid", [
    ("기간은 24개월이 아니라 18개월로 해줘", "18개월", True),
    ("기간은 24개월이 아니라 18개월로 해줘", "24개월", False),
    ("기간은 24개월 말고 18개월 정도", "18개월", False),
    ("친구는 24개월 말고 18개월", "18개월", False),
    ("24개월에서 18개월로 바꾸지 마", "18개월", False),
])
def test_revision_is_checked_even_if_model_selects_wrong_side(text, quote, valid):
    ref = ("pending", "term_months")
    row = {"question_id": ref[0], "field": ref[1], "quote": quote}
    assert bool(validate_model_quotes({"answers": [row]}, text, {ref: {}})) is valid


@pytest.mark.parametrize("subject", ["언니", "남편", "아버지"])
def test_other_owner_does_not_seed_and_self_switch_preserves_only_own_value(subject):
    from agent.consultation.context import extract_inputs

    text = f"{subject}는 월 41만원씩 적금"
    assert "monthly_contribution_krw" not in extract_inputs(text, "turn")
    assert build_scoped_request(saving_request(text), []) == (None, {})
    own = text + ", 저는 월 26만원씩 적금"
    assert extract_inputs(own, "turn")["monthly_contribution_krw"]["value"] == 260000


def test_unconfirmed_word_period_stays_open():
    row = {"question_id": "q", "field": "term_months", "quote": "열다섯 달"}
    assert not validate_model_quotes({"answers": [row]}, "열다섯 달 정도", {("q", "term_months"): {}})


@pytest.mark.parametrize("field,text", [("monthly_contribution_krw", "30만원 정도"),
                                        ("term_months", "2년 정도")])
def test_single_field_estimate_is_not_an_exact_answer(field, text):
    q = {"id": "q", "target": "supervisor", "question": field, "fields": [field], "status": "pending"}
    assert resolve_intake([q], {"guided_kind": "savings", "facts": {}}, text, "t") == ({}, {})


def test_discarded_revision_still_excludes_its_amount_from_overlapping_objectives():
    a = "적금은 30만원 말고 20만원"
    b = "20만원, 예금도 추천"
    request = pair(a, b, a + ", 예금도 추천")
    assert extract_scoped_consultation_information(request) == []


def test_comparison_basis_is_not_a_pair_of_contributions():
    from agent.consultation.branch_answers import named_branch_answers
    from tests.test_consultation_followup_flow import SCENARIOS

    rows = [{"id": sid, "fields": ["monthly_budget_krw"], "scenario_id": sid} for sid in ("a", "b")]
    text = "두 대안의 공통 월 예산은 36만원으로 비교해줘"
    assert named_branch_answers(rows, SCENARIOS, text) == {
        (sid, "monthly_budget_krw"): (360000, "36만원") for sid in ("a", "b")}
    assert not named_branch_answers(rows[:1], SCENARIOS, text)
    assert not named_branch_answers(rows, SCENARIOS, text.replace("36만원", "약 36만원"))
    for q in rows:
        q["fields"] = ["monthly_contribution_krw"]
    assert not named_branch_answers(rows, SCENARIOS, text)


def test_named_revision_keeps_other_strategy_and_rejects_ambiguous_change():
    from agent.consultation.branch_answers import named_branch_answers
    from tests.test_consultation_followup_flow import SCENARIOS, ROWS

    text = "소액 저축은 월 25만원이 아니라 16만원씩, 고액 저축은 월 42만원"
    result = named_branch_answers(ROWS, SCENARIOS, text)
    assert {qid: value for (qid, _), (value, _) in result.items()} == {"qa": 160000, "qb": 420000}
    uncertain = named_branch_answers(ROWS, SCENARIOS, text.replace("16만원씩", "16만원 정도"))
    assert {qid for qid, _ in uncertain} == {"qb"}


def test_foreign_currency_is_not_a_month_count():
    request, _ = build_scoped_request(saving_request("스무 달러를 적금에 넣고 싶어요"), [])
    assert request is None


def test_common_budget_cannot_silently_override_or_split_prior_answers():
    from agent.consultation.clarification import ClarificationInputError
    from tests.test_consultation_followup_flow import SCENARIOS

    rows = [dict(id=i, fields=["monthly_budget_krw"], scenario_id=i, question="예산",
                 status="pending", target="supervisor") for i in ("a", "b")]
    previous = {"a": {"monthly_budget_krw": 310000}}
    with pytest.raises(ClarificationInputError, match="CONFLICTING_ANSWERS"):
        resolve_intake(rows, {"facts": {}}, "공통 월 예산은 45만원으로 비교해줘", "t",
                       scenario_state=SCENARIOS, previous_partial=previous)
    assert previous == {"a": {"monthly_budget_krw": 310000}}
