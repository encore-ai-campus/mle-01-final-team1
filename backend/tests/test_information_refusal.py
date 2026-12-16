from copy import deepcopy

import pytest

from agent.profile.information_refusal import (
    classify_unavailable_reply,
    resolve_unavailable_reply,
)


INCOME = "financial_profile.monthly_net_income_krw"
HOME = "basic_profile.owns_home"
TERM = "term_months"


def binding(field, scope_type="global", scope_id=None):
    scope = {"scope_type": scope_type}

    if scope_id is not None:
        scope["scope_id"] = scope_id

    return {
        "field": field,
        "scope": scope,
        "question": "정보를 알려주세요.",
    }


@pytest.mark.parametrize("text", [
    "건너뛰기",
    "건너뛸게요",
    "답변하지 않을게요",
    "답변하고 싶지 않아요",
    "알려주고 싶지 않아요",
    "말하고 싶지 않아요",
    "공개하고 싶지 않아요",
    "비공개할게요",
    "답변을 거부합니다",
    "알려드리고 싶지 않습니다",
    " 알려주고 싶지 않아요. ",
])
def test_declined_reply(text):
    assert classify_unavailable_reply(text) == "declined"


@pytest.mark.parametrize("text", [
    "모름",
    "모르겠어요",
    "모르겠습니다",
    "모르겠어",
    "잘 모르겠어요",
    "잘 모르겠습니다",
    "미정",
    "아직 미정이에요",
    "아직 정하지 않았어요",
    "아직 결정하지 않았어요",
])
def test_unknown_reply(text):
    assert classify_unavailable_reply(text) == "missing"


@pytest.mark.parametrize("text", [
    "없어요",
    "아니요",
    "네",
    "0원",
    "300만원",
    "24개월",
    "모르겠지만 300만원 정도예요",
    "월급은 알려주고 싶지 않아요",
    "알려주고 싶지 않아요. 다른 상품 추천해 주세요",
    "추천해 주세요",
    "",
    None,
    123,
])
def test_not_explicit_unavailable_reply(text):
    assert classify_unavailable_reply(text) is None


def test_single_pending_declined():
    result = resolve_unavailable_reply(
        {"q1": binding(INCOME)},
        ["q1"],
        "알려주고 싶지 않아요",
    )

    assert result["observations"] == [{
        "field": INCOME,
        "scope": {"scope_type": "global"},
        "status": "declined",
        "source": "user_input",
        "reason": "user_declined",
    }]

    assert result["handled_question_ids"] == ["q1"]
    assert result["deferred_question_ids"] == []


def test_single_pending_unknown():
    result = resolve_unavailable_reply(
        {"q1": binding(INCOME)},
        ["q1"],
        "모르겠어요",
    )

    assert result["observations"][0]["status"] == "missing"
    assert result["observations"][0]["reason"] == "user_does_not_know"
    assert result["handled_question_ids"] == ["q1"]
    assert result["deferred_question_ids"] == ["q1"]


def test_multiple_pending_no_broadcast():
    result = resolve_unavailable_reply(
        {
            "q1": binding(INCOME),
            "q2": binding(HOME),
        },
        ["q1", "q2"],
        "알려주고 싶지 않아요",
    )

    assert result["observations"] == []
    assert result["handled_question_ids"] == []


def test_explicit_question_id():
    result = resolve_unavailable_reply(
        {
            "q1": binding(INCOME),
            "q2": binding(HOME),
        },
        ["q1", "q2"],
        "건너뛰기",
        question_id="q2",
    )

    assert result["observations"][0]["field"] == HOME
    assert result["handled_question_ids"] == ["q2"]


def test_scenario_scope_preserved():
    result = resolve_unavailable_reply(
        {"q1": binding(INCOME, "scenario", "s1")},
        ["q1"],
        "건너뛰기",
    )

    observation = result["observations"][0]

    assert observation["scope"] == {
        "scope_type": "scenario",
        "scope_id": "s1",
    }

    assert observation["source"] == "temporary_scenario"


@pytest.mark.parametrize("scope_type", [
    "consultation",
    "task",
])
def test_other_scope_preserved(scope_type):
    result = resolve_unavailable_reply(
        {"q1": binding(TERM, scope_type, "scope1")},
        ["q1"],
        "모르겠어요",
    )

    assert result["observations"][0]["scope"] == {
        "scope_type": scope_type,
        "scope_id": "scope1",
    }


def test_unknown_question_id():
    with pytest.raises(ValueError):
        resolve_unavailable_reply(
            {"q1": binding(INCOME)},
            ["q1"],
            "건너뛰기",
            question_id="q2",
        )


def test_stale_question_id():
    with pytest.raises(ValueError):
        resolve_unavailable_reply(
            {
                "q1": binding(INCOME),
                "q2": binding(HOME),
            },
            ["q1"],
            "건너뛰기",
            question_id="q2",
        )


def test_duplicate_pending_ids():
    with pytest.raises(ValueError):
        resolve_unavailable_reply(
            {"q1": binding(INCOME)},
            ["q1", "q1"],
            "건너뛰기",
        )


def test_duplicate_information_binding():
    with pytest.raises(ValueError):
        resolve_unavailable_reply(
            {
                "q1": binding(INCOME),
                "q2": binding("monthly_net_income_krw"),
            },
            ["q1", "q2"],
            "건너뛰기",
        )


def test_missing_binding():
    with pytest.raises(ValueError):
        resolve_unavailable_reply(
            {},
            ["q1"],
            "건너뛰기",
        )


def test_no_pending_question():
    result = resolve_unavailable_reply(
        {},
        [],
        "건너뛰기",
    )

    assert result["observations"] == []


def test_normal_answer_not_consumed():
    result = resolve_unavailable_reply(
        {"q1": binding(INCOME)},
        ["q1"],
        "300만원",
    )

    assert result["observations"] == []
    assert result["handled_question_ids"] == []


def test_no_input_mutation():
    bindings = {"q1": binding(INCOME)}
    pending = ["q1"]

    before = deepcopy(bindings)

    resolve_unavailable_reply(
        bindings,
        pending,
        "건너뛰기",
    )

    assert bindings == before
    assert pending == ["q1"]
