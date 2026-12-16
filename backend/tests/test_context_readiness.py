import pytest

from agent.profile.context_readiness import (
    determine_context_status,
)


def resolution():
    return {
        "resolved_information": [],
        "missing_required_fields": [],
        "question_required_fields": [],
        "unavailable_required_fields": [],
        "unresolved_conditions": [],
    }


FIELD = {
    "field": "monthly_net_income_krw",
    "requirement": "required",
    "scope": {"scope_type": "global"},
}


QUESTION = {
    "field": "monthly_net_income_krw",
    "scope": {"scope_type": "global"},
    "question": "월 실수령액은 얼마인가요?",
}


def test_ready():
    assert determine_context_status(
        resolution(), []
    ) == "ready"


@pytest.mark.parametrize("key", [
    "missing_required_fields",
    "unavailable_required_fields",
    "unresolved_conditions",
])
def test_failed_without_questions(key):
    result = resolution()
    result[key] = [FIELD]

    assert determine_context_status(
        result, []
    ) == "failed"


def test_waiting_for_user():
    result = resolution()
    result["missing_required_fields"] = [FIELD]
    result["question_required_fields"] = [FIELD]

    assert determine_context_status(
        result, [QUESTION]
    ) == "waiting_for_user"


def test_waiting_with_unresolved_condition():
    result = resolution()
    result["missing_required_fields"] = [FIELD]
    result["question_required_fields"] = [FIELD]
    result["unresolved_conditions"] = [FIELD]

    assert determine_context_status(
        result, [QUESTION]
    ) == "waiting_for_user"


def test_question_generation_failed():
    result = resolution()
    result["missing_required_fields"] = [FIELD]
    result["question_required_fields"] = [FIELD]

    assert determine_context_status(
        result, []
    ) == "failed"
