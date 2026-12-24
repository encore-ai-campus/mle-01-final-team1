"""Model-assisted scoped extraction: the model points, the server decides."""
import json
from unittest.mock import Mock, patch

import pytest

from agent.graph.execution_policy import budget_scope
from agent.profile.scoped_consultation_adapter import (
    extract_scoped_consultation_information,
)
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
