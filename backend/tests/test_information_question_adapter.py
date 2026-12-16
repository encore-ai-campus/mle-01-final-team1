from copy import deepcopy

import pytest

from agent.profile.information_question_adapter import (
    adapt_information_questions,
)
from agent.profile.information_answer_adapter import (
    convert_validated_answers,
)


INCOME = "financial_profile.monthly_net_income_krw"
TERM = "term_months"
AGE = "basic_profile.age"


def question(field, scope_type="global", scope_id=None):
    scope = {"scope_type": scope_type}

    if scope_id is not None:
        scope["scope_id"] = scope_id

    return {
        "field": field,
        "scope": scope,
        "question": "정보를 알려주세요.",
    }


def test_profile_question():
    result = adapt_information_questions([question(INCOME)])

    row = result["pending_input"][0]

    assert row["target"] == "profile"
    assert row["fields"] == [INCOME]
    assert row["status"] == "pending"
    assert row["scenario_id"] is None


def test_profile_alias():
    result = adapt_information_questions([
        question("monthly_net_income_krw")
    ])

    assert result["pending_input"][0]["fields"] == [INCOME]


@pytest.mark.parametrize("field", ["age", AGE])
def test_age_question(field):
    result = adapt_information_questions([question(field)])

    row = result["pending_input"][0]

    assert row["target"] == "supervisor"
    assert row["fields"] == ["age"]


def test_consultation_question():
    result = adapt_information_questions([
        question(TERM, "consultation", "c1")
    ])

    row = result["pending_input"][0]

    assert row["target"] == "supervisor"
    assert row["fields"] == [TERM]


@pytest.mark.parametrize("field", [INCOME, TERM, AGE])
def test_scenario_question(field):
    original = question(field, "scenario", "s1")

    result = adapt_information_questions([original])

    row = result["pending_input"][0]

    assert row["scenario_id"] == "s1"
    assert result["question_bindings"][row["id"]] == original


def test_global_scope_preserved():
    result = adapt_information_questions([question(INCOME)])

    row = result["pending_input"][0]
    binding = result["question_bindings"][row["id"]]

    assert binding["scope"] == {"scope_type": "global"}


def test_consultation_scope_preserved():
    result = adapt_information_questions([
        question(INCOME, "consultation", "c1")
    ])

    row = result["pending_input"][0]
    binding = result["question_bindings"][row["id"]]

    assert binding["scope"] == {
        "scope_type": "consultation",
        "scope_id": "c1",
    }


def test_task_scope_requires_integration():
    with pytest.raises(ValueError):
        adapt_information_questions([
            question(INCOME, "task", "t1")
        ])


def test_consultation_goals_requires_adapter():
    with pytest.raises(ValueError):
        adapt_information_questions([
            question("goals", "consultation", "c1")
        ])


def test_unique_question_ids():
    result = adapt_information_questions([
        question(INCOME),
        question(TERM),
        question(AGE),
    ])

    ids = [row["id"] for row in result["pending_input"]]

    assert len(ids) == len(set(ids)) == 3
    assert set(ids) == set(result["question_bindings"])


def test_reserved_question_ids(monkeypatch):
    from types import SimpleNamespace
    from agent.profile import information_question_adapter as adapter

    values = iter([
        SimpleNamespace(hex="existing"),
        SimpleNamespace(hex="new"),
    ])

    monkeypatch.setattr(adapter, "uuid4", lambda: next(values))

    result = adapt_information_questions(
        [question(INCOME)],
        reserved_ids={"profile_ask_existing"},
    )

    assert result["pending_input"][0]["id"] == "profile_ask_new"


def test_duplicate_question_rejected():
    with pytest.raises(ValueError):
        adapt_information_questions([
            question(INCOME),
            question("monthly_net_income_krw"),
        ])


def test_separate_scenarios():
    result = adapt_information_questions([
        question(INCOME, "scenario", "s1"),
        question(INCOME, "scenario", "s2"),
    ])

    assert len(result["pending_input"]) == 2

    assert {
        row["scenario_id"]
        for row in result["pending_input"]
    } == {"s1", "s2"}


def test_empty_questions():
    assert adapt_information_questions([]) == {
        "pending_input": [],
        "question_bindings": {},
    }


@pytest.mark.parametrize("value", [None, {}, "invalid", 123])
def test_invalid_questions(value):
    with pytest.raises(ValueError):
        adapt_information_questions(value)


def test_no_input_mutation():
    questions = [question(INCOME)]
    before = deepcopy(questions)

    result = adapt_information_questions(questions)

    assert questions == before

    row = result["pending_input"][0]
    result["question_bindings"][row["id"]]["question"] = "changed"

    assert questions == before


@pytest.mark.parametrize("field,value", [
    (INCOME, 3000000),
    (TERM, 24),
    (AGE, 26),
])
def test_question_answer_round_trip(field, value):
    result = adapt_information_questions([
        question(field, "consultation", "c1")
    ])

    row = result["pending_input"][0]

    observations = convert_validated_answers(
        result["question_bindings"],
        {row["id"]: {row["fields"][0]: value}},
    )

    assert observations[0]["field"] == field
    assert observations[0]["value"] == value
    assert observations[0]["scope"] == {
        "scope_type": "consultation",
        "scope_id": "c1",
    }
