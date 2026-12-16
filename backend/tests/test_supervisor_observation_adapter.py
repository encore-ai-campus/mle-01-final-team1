from copy import deepcopy

import pytest

from agent.profile.supervisor_request_adapter import (
    convert_prepare_request,
)
from agent.profile.supervisor_observation_adapter import (
    convert_supervisor_observations,
)
from agent.supervisor.context.profile.profile_contract import (
    prepare_request,
)
from agent.supervisor.testing.regression.test_profile_prepare_contract import (
    request,
    SAVING,
    DEPOSIT,
    INCOME,
)


def known(scope=SAVING, field="term_months",
          value=24, source="validated_session",
          ref="turn_01"):
    return {
        "scope": scope,
        "field": field,
        "value": value,
        "source": source,
        "source_ref": ref,
    }


def answer(scope=SAVING, field="term_months",
           value=24):
    return {
        "scope": scope,
        "field": field,
        "value": value,
        "question_id": "question_01",
    }


def convert(prior=None, answers=None, templates=None):
    templates = templates or ["saving_recommendation"]

    wire = prepare_request(
        request(*templates),
        known_information=prior or [],
        validated_answers=answers or [],
    )

    return convert_supervisor_observations(
        convert_prepare_request(wire)
    )


def test_empty_observations():
    result = convert()

    assert result == {
        "prior_observations": [],
        "answer_observations": [],
        "provenance": {},
    }


def test_profile_db_information():
    result = convert(prior=[
        known(
            "authenticated_profile",
            INCOME,
            3000000,
            "authenticated_profile",
        )
    ])

    observation = result["prior_observations"][0]

    assert observation["source"] == "profile_db"
    assert observation["value"] == 3000000
    assert observation["scope"] == {
        "scope_type": "global",
    }


def test_session_information():
    result = convert(prior=[known()])

    observation = result["prior_observations"][0]

    assert observation["source"] == "current_consultation"
    assert observation["value"] == 24


def test_derived_information():
    result = convert(prior=[
        known(source="derived")
    ])

    assert result["prior_observations"][0][
        "source"
    ] == "current_consultation"


def test_validated_answer():
    result = convert(answers=[answer()])

    observation = result["answer_observations"][0]

    assert observation["source"] == "user_input"
    assert observation["value"] == 24


def test_provenance_preserved():
    row = known()
    row["quote"] = "2년 동안"

    result = convert(prior=[row])

    evidence = next(
        iter(result["provenance"].values())
    )

    assert evidence["source_ref"] == "turn_01"
    assert evidence["source"] == "validated_session"
    assert evidence["quote"] == "2년 동안"


def test_distinct_template_values():
    result = convert(
        prior=[
            known(SAVING, value=24),
            known(DEPOSIT, value=12),
        ],
        templates=[
            "saving_recommendation",
            "deposit_allocation",
        ],
    )

    assert len(result["prior_observations"]) == 2

    assert {
        item["scope"]["scope_id"]: item["value"]
        for item in result["prior_observations"]
    } == {
        "saving_recommendation": 24,
        "deposit_allocation": 12,
    }


def test_confirmation_deduplicated():
    result = convert(
        prior=[
            known(
                source="user_confirmation",
                ref="question_01",
            )
        ],
        answers=[answer()],
    )

    assert result["prior_observations"] == []
    assert len(result["answer_observations"]) == 1


def test_answer_supersedes_profile():
    result = convert(
        prior=[
            known(
                "authenticated_profile",
                INCOME,
                2500000,
                "authenticated_profile",
            )
        ],
        answers=[
            answer(
                "authenticated_profile",
                INCOME,
                3000000,
            )
        ],
    )

    assert result["prior_observations"] == []
    assert result["answer_observations"][0][
        "value"
    ] == 3000000


def test_conflicting_session_answer_rejected():
    with pytest.raises(ValueError):
        convert(
            prior=[known(value=12)],
            answers=[answer(value=24)],
        )


def test_unverified_confirmation_rejected():
    with pytest.raises(ValueError):
        convert(prior=[
            known(source="user_confirmation")
        ])


def test_confirmation_reference_mismatch():
    with pytest.raises(ValueError):
        convert(
            prior=[
                known(
                    source="user_confirmation",
                    ref="wrong_question",
                )
            ],
            answers=[answer()],
        )


@pytest.mark.parametrize("source", [
    "memory",
    "user_preference",
    "recommendation",
    "unknown",
])
def test_untrusted_source_rejected(source):
    with pytest.raises(ValueError):
        convert(prior=[known(source=source)])


def test_profile_scope_mismatch():
    with pytest.raises(ValueError):
        convert(prior=[
            known(source="authenticated_profile")
        ])


def test_missing_source_reference():
    with pytest.raises(ValueError):
        convert(prior=[known(ref="")])


def test_missing_question_id():
    row = answer()
    row["question_id"] = ""

    with pytest.raises(ValueError):
        convert(answers=[row])


def test_duplicate_known_information():
    with pytest.raises(ValueError):
        convert(prior=[known(), known()])


def test_duplicate_answers():
    with pytest.raises(ValueError):
        convert(answers=[answer(), answer()])


def test_unrequested_scope():
    with pytest.raises(ValueError):
        convert(prior=[known(scope=DEPOSIT)])


def test_invalid_value():
    with pytest.raises(ValueError):
        convert(prior=[known(value=-24)])


def test_input_not_mutated():
    prior = [known()]
    answers = [answer()]

    original = deepcopy((prior, answers))

    convert(prior=prior, answers=answers)

    assert (prior, answers) == original
