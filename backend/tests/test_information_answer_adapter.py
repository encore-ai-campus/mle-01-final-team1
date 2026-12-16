from copy import deepcopy

import pytest

from agent.profile.information_answer_adapter import (
    convert_validated_answers,
)


INCOME = "financial_profile.monthly_net_income_krw"
TERM = "term_months"
HOME = "basic_profile.owns_home"


def binding(field, scope_type="global", scope_id=None):
    scope = {"scope_type": scope_type}

    if scope_id is not None:
        scope["scope_id"] = scope_id

    return {
        "field": field,
        "scope": scope,
        "question": "정보를 알려주세요.",
    }


def test_profile_answer():
    result = convert_validated_answers(
        {"q1": binding(INCOME)},
        {"q1": {INCOME: 3000000}},
    )

    assert result == [{
        "field": INCOME,
        "scope": {"scope_type": "global"},
        "status": "available",
        "value": 3000000,
        "source": "user_input",
    }]


def test_profile_alias():
    result = convert_validated_answers(
        {"q1": binding(INCOME)},
        {"q1": {"monthly_net_income_krw": 3000000}},
    )

    assert result[0]["field"] == INCOME


@pytest.mark.parametrize("scope_type", [
    "consultation",
    "task",
    "scenario",
])
def test_preserve_scope(scope_type):
    result = convert_validated_answers(
        {"q1": binding(TERM, scope_type, "scope_1")},
        {"q1": {TERM: 24}},
    )

    assert result[0]["scope"] == {
        "scope_type": scope_type,
        "scope_id": "scope_1",
    }

    assert result[0]["source"] == (
        "temporary_scenario"
        if scope_type == "scenario"
        else "user_input"
    )


def test_separate_scenarios():
    result = convert_validated_answers(
        {
            "q1": binding(INCOME, "scenario", "a"),
            "q2": binding(INCOME, "scenario", "b"),
        },
        {
            "q1": {INCOME: 2000000},
            "q2": {INCOME: 3000000},
        },
    )

    assert result[0]["scope"]["scope_id"] == "a"
    assert result[1]["scope"]["scope_id"] == "b"
    assert result[0]["value"] == 2000000
    assert result[1]["value"] == 3000000


def test_zero_is_valid():
    result = convert_validated_answers(
        {"q1": binding(INCOME)},
        {"q1": {INCOME: 0}},
    )

    assert result[0]["value"] == 0


def test_false_is_valid():
    result = convert_validated_answers(
        {"q1": binding(HOME)},
        {"q1": {HOME: False}},
    )

    assert result[0]["value"] is False


@pytest.mark.parametrize("value", [
    None,
    -100,
    True,
    "300만원",
])
def test_invalid_income(value):
    with pytest.raises(ValueError):
        convert_validated_answers(
            {"q1": binding(INCOME)},
            {"q1": {INCOME: value}},
        )


@pytest.mark.parametrize("value", [0, -1, 601])
def test_invalid_term(value):
    with pytest.raises(ValueError):
        convert_validated_answers(
            {"q1": binding(TERM)},
            {"q1": {TERM: value}},
        )


def test_unknown_question():
    with pytest.raises(ValueError):
        convert_validated_answers(
            {"q1": binding(INCOME)},
            {"q2": {INCOME: 3000000}},
        )


def test_wrong_field():
    with pytest.raises(ValueError):
        convert_validated_answers(
            {"q1": binding(INCOME)},
            {"q1": {TERM: 24}},
        )


def test_multiple_answer_fields():
    with pytest.raises(ValueError):
        convert_validated_answers(
            {"q1": binding(INCOME)},
            {"q1": {INCOME: 3000000, TERM: 24}},
        )


def test_empty_answer_fields():
    with pytest.raises(ValueError):
        convert_validated_answers(
            {"q1": binding(INCOME)},
            {"q1": {}},
        )


def test_duplicate_binding():
    with pytest.raises(ValueError):
        convert_validated_answers(
            {
                "q1": binding(INCOME),
                "q2": binding("monthly_net_income_krw"),
            },
            {},
        )


def test_partial_question_completion():
    result = convert_validated_answers(
        {
            "q1": binding(INCOME),
            "q2": binding(TERM),
        },
        {"q1": {INCOME: 3000000}},
    )

    assert len(result) == 1
    assert result[0]["field"] == INCOME


def test_empty_answers():
    assert convert_validated_answers(
        {"q1": binding(INCOME)},
        {},
    ) == []


def test_no_input_mutation():
    bindings = {"q1": binding(INCOME)}
    answers = {"q1": {INCOME: 3000000}}

    before_bindings = deepcopy(bindings)
    before_answers = deepcopy(answers)

    convert_validated_answers(bindings, answers)

    assert bindings == before_bindings
    assert answers == before_answers
