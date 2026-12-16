from copy import deepcopy

import pytest

from agent.profile.information_priority import (
    protect_validated_answers,
    resolve_information_priority,
)


def observation(
    value=24,
    source="user_input",
    scope_id="saving_recommendation",
    ref="question_01",
):
    return {
        "field": "term_months",
        "scope": {
            "scope_type": "task",
            "scope_id": scope_id,
        },
        "status": "available",
        "value": value,
        "source": source,
        "source_ref": ref,
    }


def test_empty_answers():
    current = observation()

    assert protect_validated_answers(
        [current], []
    ) == [current]


def test_answer_preserved():
    answer = observation()

    result = protect_validated_answers(
        [], [answer]
    )

    assert result == [answer]


def test_duplicate_observation_removed():
    answer = observation()

    result = protect_validated_answers(
        [answer], [answer]
    )

    assert result == [answer]


def test_answer_provenance_preserved():
    answer = observation()

    current = observation(ref="turn_01")
    current["quote"] = "24개월"

    result = protect_validated_answers(
        [current], [answer]
    )

    assert result[0]["source_ref"] == "question_01"


def test_old_session_value_replaced():
    previous = observation(
        value=12,
        source="current_consultation",
        ref="turn_00",
    )

    answer = observation(value=24)

    result = protect_validated_answers(
        [previous], [answer]
    )

    assert result == [answer]


def test_conflicting_current_input_rejected():
    current = observation(
        value=12,
        ref="turn_01",
    )

    with pytest.raises(ValueError):
        protect_validated_answers(
            [current], [observation()]
        )


@pytest.mark.parametrize("status", [
    "ambiguous",
    "invalid",
    "declined",
])
def test_unresolved_current_input_rejected(status):
    current = observation()
    current["status"] = status
    current.pop("value")

    with pytest.raises(ValueError):
        protect_validated_answers(
            [current], [observation()]
        )


def test_independent_task_scopes():
    deposit = observation(
        value=12,
        scope_id="deposit_allocation",
    )

    saving = observation(value=24)

    result = protect_validated_answers(
        [deposit], [saving]
    )

    assert len(result) == 2


def test_duplicate_answers_rejected():
    with pytest.raises(ValueError):
        protect_validated_answers(
            [], [observation(), observation()]
        )


def test_invalid_answer_source():
    answer = observation(
        source="current_consultation"
    )

    with pytest.raises(ValueError):
        protect_validated_answers([], [answer])


def test_priority_keeps_answer_reference():
    answer = observation()

    protected = protect_validated_answers(
        [observation(ref="turn_01")],
        [answer],
    )

    result = resolve_information_priority(
        protected
    )

    assert result == [answer]


def test_inputs_not_mutated():
    current = [observation()]
    answers = [observation()]

    original = deepcopy((current, answers))

    protect_validated_answers(current, answers)

    assert (current, answers) == original
