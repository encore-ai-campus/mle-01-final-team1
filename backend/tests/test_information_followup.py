from copy import deepcopy

import pytest

from agent.profile.information_followup import (
    process_information_followup,
)
from agent.profile.information_question_adapter import (
    adapt_information_questions,
)
from agent.profile.requirement_resolution import (
    resolve_requirements,
)
from agent.profile.information_questions import (
    build_information_questions,
)


INCOME = "financial_profile.monthly_net_income_krw"
TERM = "term_months"
HOME = "basic_profile.owns_home"


def scope(scope_type="global", scope_id=None):
    result = {"scope_type": scope_type}

    if scope_id is not None:
        result["scope_id"] = scope_id

    return result


def request(field, info_scope=None):
    return {
        "field": field,
        "requirement": "required",
        "scope": info_scope or scope(),
    }


def observation(
    field,
    status="missing",
    *,
    value=None,
    source="user_input",
    reason=None,
    info_scope=None,
):
    result = {
        "field": field,
        "scope": info_scope or scope(),
        "status": status,
        "source": source,
    }

    if status == "available":
        result["value"] = value

    if reason is not None:
        result["reason"] = reason

    return result


def prepare(requests, observations):
    resolution = resolve_requirements(
        requests, observations
    )

    questions = build_information_questions(
        resolution["question_required_fields"],
        resolution["resolved_information"],
    )

    adapted = adapt_information_questions(questions)

    return (
        adapted["question_bindings"],
        list(adapted["question_bindings"]),
    )


def run(requests, observations, **kwargs):
    bindings, ids = prepare(requests, observations)

    return process_information_followup(
        requests,
        observations,
        bindings,
        ids,
        **kwargs,
    )


@pytest.mark.parametrize("field,value", [
    (INCOME, 3000000),
    (TERM, 24),
    (HOME, False),
    (INCOME, 0),
])
def test_valid_answer_ready(field, value):
    requests = [request(field)]
    observations = [observation(field)]
    bindings, ids = prepare(requests, observations)

    result = process_information_followup(
        requests,
        observations,
        bindings,
        ids,
        validated_answers={ids[0]: {field: value}},
    )

    assert result["status"] == "ready"
    assert result["pending_questions"] == []
    assert result["resolution"]["resolved_information"][0]["value"] == value


@pytest.mark.parametrize("text,status", [
    ("건너뛰기", "declined"),
    ("알려주고 싶지 않아요", "declined"),
    ("모르겠어요", "missing"),
    ("미정", "missing"),
])
def test_unavailable_answer_no_repeated_question(text, status):
    result = run(
        [request(INCOME)],
        [observation(INCOME)],
        reply_text=text,
    )

    assert result["status"] == "failed"
    assert result["pending_questions"] == []
    assert result["resolution"]["resolved_information"][0]["status"] == status
    assert len(result["resolution"]["missing_required_fields"]) == 1


def test_unknown_blocks_old_database_value():
    requests = [request(INCOME)]

    observations = [
        observation(
            INCOME,
            "available",
            value=3000000,
            source="profile_db",
        ),
        observation(
            INCOME,
            "missing",
            reason="user_does_not_know",
        ),
    ]

    resolution = resolve_requirements(
        requests, observations
    )

    assert resolution["resolved_information"][0]["status"] == "missing"
    assert resolution["question_required_fields"] == []
    assert len(resolution["unavailable_required_fields"]) == 1


@pytest.mark.parametrize("old_status,reason", [
    ("declined", "user_declined"),
    ("missing", "user_does_not_know"),
    ("available", None),
    ("ambiguous", "conflicting_information"),
    ("invalid", None),
])
def test_new_answer_replaces_old_observation(old_status, reason):
    requests = [request(INCOME)]

    observations = [
        observation(
            INCOME,
            old_status,
            value=1000000,
            reason=reason,
        ),
    ]

    bindings, ids = prepare(
        requests,
        [observation(INCOME)],
    )

    result = process_information_followup(
        requests,
        observations,
        bindings,
        ids,
        validated_answers={
            ids[0]: {INCOME: 3000000},
        },
    )

    assert result["status"] == "ready"
    assert len(result["observations"]) == 1
    assert result["observations"][0]["value"] == 3000000


def test_database_observation_preserved():
    requests = [request(INCOME)]

    observations = [
        observation(
            INCOME,
            "available",
            value=2000000,
            source="profile_db",
        ),
    ]

    bindings, ids = prepare(
        requests,
        [observation(INCOME)],
    )

    result = process_information_followup(
        requests,
        observations,
        bindings,
        ids,
        validated_answers={
            ids[0]: {INCOME: 3000000},
        },
    )

    assert len(result["observations"]) == 2
    assert result["status"] == "ready"
    assert result["resolution"]["resolved_information"][0]["value"] == 3000000


def test_partial_answer_keeps_other_question():
    requests = [
        request(INCOME),
        request(TERM),
    ]

    observations = [
        observation(INCOME),
        observation(TERM),
    ]

    bindings, ids = prepare(requests, observations)

    result = process_information_followup(
        requests,
        observations,
        bindings,
        ids,
        validated_answers={
            ids[0]: {INCOME: 3000000},
        },
    )

    assert result["status"] == "waiting_for_user"
    assert len(result["pending_questions"]) == 1
    assert result["pending_questions"][0]["field"] == TERM


def test_declined_one_question_keeps_other_question():
    requests = [
        request(INCOME),
        request(TERM),
    ]

    observations = [
        observation(INCOME),
        observation(TERM),
    ]

    bindings, ids = prepare(requests, observations)

    result = process_information_followup(
        requests,
        observations,
        bindings,
        ids,
        reply_text="건너뛰기",
        reply_question_id=ids[0],
    )

    assert result["status"] == "waiting_for_user"
    assert len(result["pending_questions"]) == 1
    assert result["pending_questions"][0]["field"] == TERM


def test_ambiguous_refusal_does_not_change_all_questions():
    result = run(
        [request(INCOME), request(TERM)],
        [observation(INCOME), observation(TERM)],
        reply_text="건너뛰기",
    )

    assert result["status"] == "waiting_for_user"
    assert len(result["pending_questions"]) == 2
    assert result["handled_question_ids"] == []


def test_scenario_answer_does_not_overwrite_global():
    scenario = scope("scenario", "s1")

    requests = [
        request(INCOME),
        request(INCOME, scenario),
    ]

    observations = [
        observation(
            INCOME,
            "available",
            value=2000000,
            source="profile_db",
        ),
        observation(
            INCOME,
            info_scope=scenario,
        ),
    ]

    bindings, ids = prepare(requests, observations)

    result = process_information_followup(
        requests,
        observations,
        bindings,
        ids,
        validated_answers={
            ids[0]: {INCOME: 4000000},
        },
    )

    resolved = result["resolution"]["resolved_information"]

    assert result["status"] == "ready"

    values = {
        item["scope"]["scope_type"]: item["value"]
        for item in resolved
    }

    assert values == {
        "global": 2000000,
        "scenario": 4000000,
    }


def test_unknown_answer_id_rejected():
    with pytest.raises(ValueError):
        run(
            [request(INCOME)],
            [observation(INCOME)],
            validated_answers={
                "unknown": {INCOME: 3000000},
            },
        )


def test_answer_and_refusal_conflict():
    requests = [request(INCOME)]
    observations = [observation(INCOME)]
    bindings, ids = prepare(requests, observations)

    with pytest.raises(ValueError):
        process_information_followup(
            requests,
            observations,
            bindings,
            ids,
            validated_answers={
                ids[0]: {INCOME: 3000000},
            },
            reply_text="건너뛰기",
        )


def test_no_input_mutation():
    requests = [request(INCOME)]
    observations = [observation(INCOME)]
    bindings, ids = prepare(requests, observations)

    before = deepcopy((
        requests, observations, bindings, ids
    ))

    process_information_followup(
        requests,
        observations,
        bindings,
        ids,
        reply_text="모르겠어요",
    )

    assert (
        requests, observations, bindings, ids
    ) == before
