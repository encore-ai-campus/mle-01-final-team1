from copy import deepcopy

import pytest

from agent.profile.information_questions import (
    get_question_text,
    build_information_questions,
)
from agent.profile.information_fields import (
    PROFILE_FIELDS,
    CONSULTATION_FIELDS,
)


INCOME = "financial_profile.monthly_net_income_krw"
ASSETS = "financial_profile.total_assets_krw"

GLOBAL = {"scope_type": "global"}

ALL_FIELDS = sorted(
    PROFILE_FIELDS
    | CONSULTATION_FIELDS
    | {"basic_profile.age"}
)


def request(field=INCOME, requirement="required", scope=None):
    return {
        "field": field,
        "requirement": requirement,
        "scope": deepcopy(
            GLOBAL if scope is None else scope
        ),
    }


def observation(
    field=INCOME,
    status="missing",
    source="profile_db",
    value=None,
    scope=None,
):
    result = {
        "field": field,
        "scope": deepcopy(
            GLOBAL if scope is None else scope
        ),
        "status": status,
    }

    if source is not None:
        result["source"] = source

    if status == "available":
        result["value"] = value

    return result


# 1. Question template coverage

@pytest.mark.parametrize("field", ALL_FIELDS)
def test_all_registered_fields(field):
    question = get_question_text(field)

    assert isinstance(question, str)
    assert question.strip()
    assert question.endswith("?")


def test_income_question_distinguishes_tax_basis():
    assert "세후" in get_question_text(INCOME)
    assert "세전" in get_question_text(
        "financial_profile.annual_gross_income_krw"
    )


def test_profile_alias_question():
    assert get_question_text(
        "monthly_net_income_krw"
    ) == get_question_text(INCOME)


def test_unknown_field_rejected():
    with pytest.raises(ValueError):
        get_question_text("unknown_field")


# 2. Required information questions

def test_missing_required_information():
    questions = build_information_questions(
        [request()],
        [observation()],
    )

    assert len(questions) == 1
    assert questions[0]["field"] == INCOME
    assert questions[0]["scope"] == GLOBAL
    assert questions[0]["reason"] == "missing"
    assert "세후" in questions[0]["question"]


def test_ambiguous_information_question():
    questions = build_information_questions(
        [request()],
        [observation(status="ambiguous")],
    )

    assert len(questions) == 1
    assert "정확히 확인" in questions[0]["question"]


@pytest.mark.parametrize("source", [
    "user_input",
    "current_consultation",
])
def test_invalid_user_input_question(source):
    questions = build_information_questions(
        [request()],
        [observation(
            status="invalid",
            source=source,
        )],
    )

    assert len(questions) == 1
    assert "다시 확인" in questions[0]["question"]


def test_observation_reason_preserved():
    item = observation(status="ambiguous")
    item["reason"] = "conflicting_information"

    questions = build_information_questions(
        [request()],
        [item],
    )

    assert questions[0]["reason"] == (
        "conflicting_information"
    )


# 3. Information that must not trigger questions

@pytest.mark.parametrize("status", [
    "available",
    "declined",
    "failed",
    "not_loaded",
    "not_applicable",
])
def test_non_question_status(status):
    questions = build_information_questions(
        [request()],
        [observation(
            status=status,
            value=3000000,
        )],
    )

    assert questions == []


def test_invalid_database_information_not_asked():
    questions = build_information_questions(
        [request()],
        [observation(status="invalid")],
    )

    assert questions == []


@pytest.mark.parametrize("status", [
    "missing",
    "ambiguous",
    "invalid",
])
def test_optional_information_not_asked(status):
    questions = build_information_questions(
        [request(requirement="optional")],
        [observation(
            status=status,
            source="user_input",
        )],
    )

    assert questions == []


def test_missing_observation_not_asked():
    assert build_information_questions(
        [request()],
        [],
    ) == []


# 4. Duplicate and multiple questions

def test_duplicate_request_only_one_question():
    questions = build_information_questions(
        [request(), request()],
        [observation()],
    )

    assert len(questions) == 1


def test_alias_duplicate_only_one_question():
    questions = build_information_questions(
        [
            request(),
            request("monthly_net_income_krw"),
        ],
        [observation()],
    )

    assert len(questions) == 1


def test_multiple_missing_fields():
    questions = build_information_questions(
        [
            request(),
            request(ASSETS),
        ],
        [
            observation(),
            observation(ASSETS),
        ],
    )

    assert len(questions) == 2
    assert {
        item["field"] for item in questions
    } == {INCOME, ASSETS}


def test_duplicate_observations_rejected():
    with pytest.raises(ValueError):
        build_information_questions(
            [request()],
            [observation(), observation()],
        )


# 5. Scope isolation

@pytest.mark.parametrize("scope_type", [
    "consultation",
    "scenario",
    "task",
])
def test_question_scope_preserved(scope_type):
    scope = {
        "scope_type": scope_type,
        "scope_id": "scope-1",
    }

    questions = build_information_questions(
        [request(scope=scope)],
        [observation(scope=scope)],
    )

    assert len(questions) == 1
    assert questions[0]["scope"] == scope


def test_other_scenario_not_used():
    questions = build_information_questions(
        [request(scope={
            "scope_type": "scenario",
            "scope_id": "scenario-1",
        })],
        [observation(scope={
            "scope_type": "scenario",
            "scope_id": "scenario-2",
        })],
    )

    assert questions == []


def test_global_observation_not_used_for_scenario():
    questions = build_information_questions(
        [request(scope={
            "scope_type": "scenario",
            "scope_id": "scenario-1",
        })],
        [observation()],
    )

    assert questions == []


# 6. Input safety

def test_empty_inputs():
    assert build_information_questions([], []) == []


@pytest.mark.parametrize("invalid", [None, {}, "invalid", 1])
def test_invalid_request_container(invalid):
    with pytest.raises(ValueError):
        build_information_questions(invalid, [])


@pytest.mark.parametrize("invalid", [None, {}, "invalid", 1])
def test_invalid_observation_container(invalid):
    with pytest.raises(ValueError):
        build_information_questions([], invalid)


def test_inputs_not_modified():
    requests = [request()]
    observations = [observation()]

    original_requests = deepcopy(requests)
    original_observations = deepcopy(observations)

    build_information_questions(
        requests,
        observations,
    )

    assert requests == original_requests
    assert observations == original_observations


def test_question_scope_independent_copy():
    req = request()

    questions = build_information_questions(
        [req],
        [observation()],
    )

    questions[0]["scope"]["scope_type"] = "scenario"

    assert req["scope"] == GLOBAL
