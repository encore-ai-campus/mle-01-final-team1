"""Model-assisted scoped extraction: the model points, the server decides."""
import json
from unittest.mock import Mock, patch

import pytest

from agent.graph.execution_policy import budget_scope
from agent.profile.scoped_consultation_adapter import (
    extract_scoped_consultation_information,
)
from agent.consultation.context_hints import build_context_hints
from agent.profile.scoped_extraction import (
    OpenAIScopedExtractor,
    build_scoped_request,
    supplement_scoped_information,
)
from tests.test_fallback_extraction_api import (
    MODULE,
    make_budget,
    mock_http_response,
)
from tests.test_scoped_consultation_adapter import (
    DEPOSIT,
    SAVING,
    converted,
    field,
    objective,
    values,
)


TEXT = "별도로 굴릴 수 있는 700만원 중 비상금 200만원을 뺀 6개월 예금 추천"


def deposit(text=TEXT):
    req = converted()
    req["user_text"] = text
    req["objectives"] = [objective(DEPOSIT, text)]
    req["internal_request"]["information_requests"] = [
        field("deposit_total_krw", DEPOSIT),
        field("emergency_reserve_krw", DEPOSIT),
        field("term_months", DEPOSIT),
    ]
    return req


def supplement(req, model):
    return supplement_scoped_information(
        req, extract_scoped_consultation_information(req), model=model,
    )


def answer(*quotes):
    def model(request):
        return {"assignments": [
            {"id": slot["id"], "quote": quote}
            for slot, quote in zip(request["slots"], quotes)
        ]}
    return Mock(side_effect=model)


def test_advisory_context_hints_reach_profile_scoped_extractor():
    text = "기간은 2년 말고 1년. 매월 35만원 적금 추천"
    req = saving_request(text)
    req["context_hints"] = build_context_hints(text)

    request, _ = build_scoped_request(req, [])
    assert request["context_hints"] == req["context_hints"]
    slot = next(row for row in request["slots"] if row["field"] == "term_months")
    assert slot["expressions"] == ["2년", "1년"]

    extractor = OpenAIScopedExtractor(api_key="test", model="test")
    extractor.validate_request(request)


def test_scoped_extractor_keeps_legacy_request_without_context_hints():
    req = saving_request("매월 35만원씩 2년 적금 추천")
    request, _ = build_scoped_request(req, [])
    assert "context_hints" not in request
    OpenAIScopedExtractor(api_key="test", model="test").validate_request(request)


def test_only_open_fields_and_unused_expressions_are_offered():
    req = deposit()
    request, _ = build_scoped_request(
        req, extract_scoped_consultation_information(req),
    )

    slot, = request["slots"]
    assert slot["label"] == "운용할 보유자금"
    assert "비상금을 빼기 전" in slot["meaning"]
    assert slot["expressions"] == ["700만원"]


def test_server_parses_the_selected_expression():
    row, = supplement(deposit(), answer("700만원"))

    assert row["value"] == 7000000
    assert row["quote"] == "700만원"
    assert row["source"] == "user_input"


@pytest.mark.parametrize("response", [
    None,
    {},
    {"assignments": [{"id": "slot_1", "quote": "900만원"}]},
    {"assignments": [{"id": "slot_1", "quote": "200만원"}]},
    {"assignments": [{"id": "slot_9", "quote": "700만원"}]},
    {"assignments": [{"id": "slot_1", "quote": "700만원", "value": 1}]},
    {"assignments": [{"id": "slot_1", "quote": "700만원"}] * 2},
])
def test_ungrounded_response_leaves_the_question(response):
    assert supplement(deposit(), Mock(return_value=response)) == []


def test_model_failure_leaves_the_question():
    assert supplement(deposit(), Mock(side_effect=TimeoutError)) == []
    assert supplement(deposit(), None) == []


@pytest.mark.parametrize("text", [
    "6개월 예금 추천",
    "현금 700만원 정도로 6개월 예금 추천",
    "친구의 현금 700만원으로 6개월 예금 추천",
    "월급 300만원, 6개월 예금 추천",
])
def test_no_call_without_an_exact_eligible_value(text):
    model = answer("700만원")

    assert supplement(deposit(text), model) == []
    model.assert_not_called()


def test_no_call_when_rules_are_complete():
    model = answer()

    assert supplement(converted(), model) == []
    model.assert_not_called()


def test_same_expression_cannot_fill_two_tasks():
    text = "적금은 100만원 굴릴래"
    req = converted()
    req["user_text"] = text + ". 예금도 추천"
    req["objectives"] = [
        objective(SAVING, text), objective(DEPOSIT, "예금도 추천"),
    ]
    rows = supplement(req, answer("100만원"))

    assert values(rows) == {(SAVING, "monthly_contribution_krw"): 1000000}


def test_client_reuses_budgeted_transport():
    api = OpenAIScopedExtractor(api_key="test-key", model="test-model")
    raw = {"status": "completed", "output": [{
        "type": "function_call",
        "name": "assign_expressions",
        "arguments": json.dumps(
            {"assignments": [{"id": "slot_1", "quote": "700만원"}]},
            ensure_ascii=False,
        ),
    }]}
    budget = make_budget()

    with patch(MODULE + ".urlopen", return_value=mock_http_response(raw)) as opened:
        with budget_scope(budget):
            row, = supplement(deposit(), api)

    assert row["value"] == 7000000
    payload = json.loads(opened.call_args.args[0].data)
    tool, = payload["tools"]
    assert tool["name"] == payload["tool_choice"]["name"] == "assign_expressions"
    assert "profile_scoped" in budget.report()["llm_calls_by_role"]



def saving_request(text):
    req = converted()
    req["user_text"] = text
    req["objectives"] = [objective(SAVING, text)]
    req["internal_request"]["information_requests"] = [
        field("monthly_contribution_krw", SAVING), field("term_months", SAVING),
    ]
    return req


@pytest.mark.parametrize("text,old,current,expected", [
    ("기존 월 30만원에서 20만원으로 바꿨어", "30만원", "20만원", 200000),
    ("월 30만원씩 저축하다가 20만원으로 바꿨어. 적금 추천", "30만원", "20만원", 200000),
    ("매달 35만원씩 저축하는 건 부담돼서 18만원만 넣고 싶어", "35만원", "18만원", 180000),
    ("매월 42만원씩 저축하려다 2만원으로 줄였어", "42만원", "2만원", 20000),
    ("매달 50만원씩 말고 27만원씩 넣을 적금 추천", "50만원", "27만원", 270000),
])
def test_profile_reviews_competing_amounts_once(text, old, current, expected):
    from agent.profile.scoped_extraction import resolve_scoped_inputs
    req = saving_request(text)
    existing = {"prior_observations": [], "answer_observations": []}
    assert extract_scoped_consultation_information(req) == []
    request, _ = build_scoped_request(req, [])
    slot, = request["slots"]
    assert slot["expressions"] == [old, current]
    schema = OpenAIScopedExtractor(api_key="test", model="test").schema(request)
    assert set(schema["properties"]["assignments"]["items"]["required"]) == {
        "id", "quote", "role", "previous_quote"}
    row = {"id": slot["id"], "quote": current, "role": "replacement", "previous_quote": old}
    model = Mock(return_value={"assignments": [row]})
    result, = resolve_scoped_inputs(req, existing, model=model)
    model.assert_called_once()
    assert (result["value"], result["quote"], result["source_ref"]) == (expected, current, "turn_01")
    for bad in [dict(row, previous_quote=current), dict(row, previous_quote="1억원"),
                dict(row, quote=old, previous_quote=current), dict(row, value=123)]:
        assert supplement(req, Mock(return_value={"assignments": [bad]})) == []
    assert resolve_scoped_inputs(req, existing, model=Mock(side_effect=TimeoutError)) == []


def test_profile_binds_korean_amount_and_period_without_normalizing_evidence():
    req = saving_request("한 달에 삼십만 원씩 이 년 동안 넣을 적금을 찾아줘.")
    request, _ = build_scoped_request(req, [])
    model = Mock(return_value={"assignments": [
        {"id": slot["id"], "quote": slot["expressions"][0]} for slot in request["slots"]
    ]})
    result = supplement(req, model)
    assert {(r["quote"], r["value"]) for r in result} == {("삼십만 원", 300000), ("이 년", 24)}


@pytest.mark.parametrize("text", [
    "친구가 매달 삼십만원씩 넣을 적금",
    "격주로 이십만원씩 저축할래", "매달 삼십십만원씩 저축할래",
    "삼십만원 말고 적금은 아직 미정", "매주 15만원씩 저축할래",
    "일억 삼천만원으로 적금 추천", "일 년 반 동안 저축할래",
])
def test_no_numeric_autofill_without_supported_evidence(text):
    model = Mock()
    req = saving_request(text)
    assert not extract_scoped_consultation_information(req)
    assert not supplement(req, model)
    model.assert_not_called()


def test_revision_retains_independent_amount_and_changes_period():
    req = saving_request("기간은 2년 말고 1년. 매월 35만원 적금 추천")
    request, _ = build_scoped_request(req, [])
    rows = []
    for slot in request["slots"]:
        period = "1년" in slot["expressions"]
        rows.append({"id": slot["id"], "role": "replacement" if period else "current",
                     "quote": "1년" if period else "35만원", "previous_quote": "2년" if period else ""})
    assert values(supplement(req, Mock(return_value={"assignments": rows}))) == {
        (SAVING, "monthly_contribution_krw"): 350000, (SAVING, "term_months"): 12,
    }


def test_background_holding_is_not_a_replacement():
    req = saving_request("별도로 월 19만원씩 넣을 새 적금 추천해줘. 기존 적금은 매달 31만원씩 넣어.")
    response = {"assignments": [{"id": "slot_1", "role": "current", "quote": "19만원", "previous_quote": ""}]}
    assert values(supplement(req, Mock(return_value=response))) == {
        (SAVING, "monthly_contribution_krw"): 190000,
    }


def test_current_heuristic_is_not_a_trusted_session_answer():
    from agent.supervisor.engine.execution.prepared_runtime import _defer_provisional_inputs
    text = "월 40만원씩 저축할래. 다시 생각해보니 25만원으로 바꿀게."
    key = "monthly_contribution_krw"
    scope = "template:" + SAVING
    request = {"objectives": [objective(SAVING, text)], "optional_information": [],
               "required_information": [{"scope": scope, "field": key}]}
    row = {"value": 400000, "source": "user_reported", "source_turn_id": "t"}
    source = {"turn_id": "t", "consultation_context": {"facts": {key: row}}}
    view, held = _defer_provisional_inputs(request, source)
    assert held == {(scope, key)}
    assert not view["consultation_context"]["facts"]
    assert source["consultation_context"]["facts"][key] == row
    assert not _defer_provisional_inputs(request, dict(source, turn_id="later"))[1]
    source["pending_input"] = [{"status": "resolved", "answers": {key: 400000}}]
    assert not _defer_provisional_inputs(request, source)[1]


@pytest.mark.parametrize("text", [
    "월급은 약 300만원이고 매달 20만원씩 적금",
    "매달 20만원, 기간은 3년 이상",
    "친구는 월 30만원, 나는 매달 20만원씩 적금",
    "적금은 월 20만원에 2년 또는 3년",
])
def test_exact_amount_survives_independent_uncertainty(text):
    request, _ = build_scoped_request(saving_request(text), [])
    slot, = request["slots"]
    assert "20만원" in slot["expressions"]
    if slot["expressions"] != ["20만원"]:
        assert slot.get("nominal_expressions") == ["약 300만원"]
    a, b = map(int, slot["evidence"]["20만원"].split(":"))
    assert text[a:b] == "20만원"


@pytest.mark.parametrize("text", [
    "격주로 통장에 10만원씩 저축", "3천5백만원 적금", "월 20~30만원",
    "월 - 20만원", "월 2,00만원", "적금 2년 또는 3년",
])
def test_no_incomplete_or_ambiguous_slot(text):
    assert build_scoped_request(saving_request(text), []) == (None, {})


def test_equal_amounts_are_distinct_sources():
    req = converted()
    left, right = "적금에 20만원", "예금에 20만원"
    req["user_text"] = left + ", " + right
    req["objectives"] = [objective(SAVING, left), objective(DEPOSIT, right)]
    req["internal_request"]["information_requests"] = [
        field("monthly_contribution_krw", SAVING), field("deposit_total_krw", DEPOSIT),
    ]
    rows = supplement_scoped_information(req, [], model=answer("20만원", "20만원"))
    assert values(rows) == {
        (SAVING, "monthly_contribution_krw"): 200000, (DEPOSIT, "deposit_total_krw"): 200000,
    }


def test_ungrounded_period_does_not_discard_independent_amount():
    req = saving_request("매월 22만원씩 2년 적금")
    rows = supplement_scoped_information(req, [], model=answer("22만원", "8년"))
    assert values(rows) == {(SAVING, "monthly_contribution_krw"): 220000}


def test_change_review_is_directional():
    req = saving_request("월 30만원에서 20만원으로 바꿨어")

    def review(current, previous):
        row = {"id": "slot_1", "role": "replacement", "quote": current, "previous_quote": previous}
        return supplement_scoped_information(req, [], model=Mock(return_value={"assignments": [row]}))

    assert values(review("20만원", "30만원")) == {(SAVING, "monthly_contribution_krw"): 200000}
    assert not review("30만원", "20만원")


@pytest.mark.parametrize("choice", ["current", "historical", "unknown", "omitted"])
def test_repeated_literal_requires_server_occurrence(choice):
    text = "기존 월 25만원 유지하고 새 적금 월 25만원"
    req = saving_request(text)
    request, _ = build_scoped_request(req, [])
    slot, = request["slots"]
    old, current = slot["occurrences"]
    row = {"id": slot["id"], "quote": "25만원"}
    if choice != "omitted":
        row["evidence_id"] = {"current": current["id"], "historical": old["id"], "unknown": "0:1"}[choice]
    spans = {}
    rows = supplement_scoped_information(req, [], source_spans=spans,
                                         model=Mock(return_value={"assignments": [row]}))
    if choice == "current":
        assert rows[0]["value"] == 250000
        start, end = next(iter(spans.values()))
        assert start == text.rindex("25만원") and text[start:end] == "25만원"
    else:
        assert not rows and not spans


@pytest.mark.parametrize("text", ["매달25만원2년", "2년25만원씩", "25 만 원 씩 24 개 월", "2 년 동안 25 만 원 씩"])
def test_adjacent_units_do_not_hide_a_sibling(text):
    req = saving_request(text)
    literal = extract_scoped_consultation_information(req)
    def select(request):
        return {"assignments": [{"id": s["id"], "quote": s["expressions"][0]} for s in request["slots"]]}
    rows = literal + supplement_scoped_information(req, literal, model=select)
    assert values(rows) == {(SAVING, "monthly_contribution_krw"): 250000, (SAVING, "term_months"): 24}


def test_word_order_and_spacing_matrix():
    """Same facts across permutations. A replay selects only server-listed expressions."""
    from itertools import product
    from agent.profile.scoped_extraction import resolve_scoped_inputs

    existing = {"prior_observations": [], "answer_observations": []}
    variants = product(["월", "매 달", "한 달에"], ["25만원", "25 만 원"],
                       ["2년", "24 개 월"], ["", " ", ", "], [False, True])
    for cadence, amount, term, separator, reverse in variants:
        parts = [cadence + amount + "씩", term]
        text = separator.join(parts[::-1] if reverse else parts) + " 적금 추천"
        model = Mock(side_effect=lambda request: {"assignments": [
            {"id": slot["id"], "quote": slot["expressions"][0]}
            for slot in reversed(request["slots"])
        ]})
        rows = resolve_scoped_inputs(saving_request(text), existing, model=model)
        assert model.call_count <= 1
        assert values(rows) == {(SAVING, "monthly_contribution_krw"): 250000,
                                (SAVING, "term_months"): 24}, text
        assert all(row["quote"] in text for row in rows)


def test_unrelated_approximate_income_does_not_veto_the_next_contribution():
    req = saving_request("월급은 약 300만원인데 매달 20만원 저축")
    def select(request):
        slot, = request["slots"]
        row = {"id": slot["id"], "quote": "20만원"}
        if slot.get("semantic_review"):
            row["interpretation"] = "task_value"
        if len(slot["expressions"]) > 1:
            row.update(role="current", previous_quote="")
        return {"assignments": [row]}
    rows = supplement_scoped_information(req, [], model=select)
    assert values(rows) == {(SAVING, "monthly_contribution_krw"): 200000}
    request, _ = build_scoped_request(req, [])
    slot, = request["slots"]
    wrong = {"id": slot["id"], "quote": "약 300만원", "interpretation": "nominal_budget",
             "role": "current", "previous_quote": ""}
    assert not supplement_scoped_information(req, [], model=Mock(return_value={"assignments": [wrong]}))
