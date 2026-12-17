from copy import deepcopy

import pytest

from agent.profile.supervisor_request_adapter import (
    convert_prepare_request,
)
from agent.profile.supervisor_observation_adapter import (
    convert_supervisor_observations,
)
from agent.profile.supervisor_response_adapter import (
    convert_prepare_response,
)
from agent.profile.prepare_context import prepare_context

from agent.supervisor.context.profile.profile_contract import (
    prepare_request,
    decode_response,
)
from agent.supervisor.testing.regression.test_profile_prepare_contract import (
    request,
    Validator,
    SAVING,
    INCOME,
)

from datetime import date
from unittest.mock import MagicMock
from uuid import uuid4


TEXT = "매달 50만원씩 24개월 적금 추천"
OWNER = str(uuid4())


def observation(field, value, quote):
    return {
        "field": field,
        "scope": {
            "scope_type": "task",
            "scope_id": "saving_recommendation",
        },
        "status": "available",
        "value": value,
        "source": "user_input",
        "source_ref": "t",
        "quote": quote,
    }


def execution(
    observations=None,
    known=None,
    answers=None,
    income=None,
    allow_questions=True,
):
    original = request(
        "saving_recommendation",
        q=TEXT,
    )

    wire = prepare_request(
        original,
        known_information=known or [],
        validated_answers=answers or [],
    )

    wire["allow_user_question"] = allow_questions

    converted = convert_prepare_request(wire)
    existing = convert_supervisor_observations(
        converted
    )

    if observations is None:
        observations = [
            observation(
                "term_months",
                24,
                "24개월",
            ),
            observation(
                "monthly_contribution_krw",
                500000,
                "50만원",
            ),
        ]

    result = prepare_context(
        converted["internal_request"],
        observations=[
            *existing["prior_observations"],
            *existing["answer_observations"],
            *observations,
        ],
        get_profile_fields=lambda fields: {
            "financial_profile": {
                "monthly_net_income_krw": income,
            }
        },
        memory_service=MagicMock(),
        authenticated_user_id=OWNER,
        as_of=date(2026, 12, 16),
    )

    return original, {
        "converted_request": converted,
        "internal_result": result,
        "provenance": existing["provenance"],
    }


def test_response_identity():
    req, data = execution()

    response = convert_prepare_response(data)

    for field in (
        "request_id",
        "consultation_id",
        "turn_id",
    ):
        assert response[field] == req[field]


def test_current_information_decoded():
    req, data = execution()

    response = convert_prepare_response(data)

    decoded = decode_response(
        req,
        response,
        Validator(),
    )

    assert decoded["resolved"][
        SAVING, "term_months"
    ]["value"] == 24


def test_current_quote_preserved():
    req, data = execution()

    decoded = decode_response(
        req,
        convert_prepare_response(data),
        Validator(),
    )

    assert decoded["source_quotes"][
        SAVING, "term_months"
    ] == "24개월"


def test_optional_gap():
    _, data = execution()

    response = convert_prepare_response(data)

    assert response["status"] == "ready_with_gaps"
    assert response["pending_questions"] == []


def test_ready_with_profile():
    req, data = execution(income=3000000)

    response = convert_prepare_response(data)

    assert response["status"] == "ready"

    decoded = decode_response(
        req,
        response,
        Validator(),
    )

    assert decoded["resolved"][
        "authenticated_profile", INCOME
    ]["value"] == 3000000


def test_required_gap_question():
    req, data = execution(observations=[])

    response = convert_prepare_response(data)

    assert response["status"] == "waiting_for_user"

    decoded = decode_response(
        req,
        response,
        Validator(),
    )

    assert decoded["status"] == "needs_user_input"
    assert decoded["questions"]


def test_question_permission():
    _, data = execution(
        observations=[],
        allow_questions=False,
    )

    response = convert_prepare_response(data)

    assert response["pending_questions"] == []
    assert response["status"] == "failed"


def test_fabricated_quote_rejected():
    _, data = execution()

    for row in data["internal_result"][
        "resolved_information"
    ]:
        if row["field"] == "term_months":
            row["quote"] = "36개월"

    with pytest.raises(ValueError):
        convert_prepare_response(data)


def test_wrong_turn_rejected():
    _, data = execution()

    for row in data["internal_result"][
        "resolved_information"
    ]:
        if row["field"] == "term_months":
            row["source_ref"] = "wrong_turn"

    with pytest.raises(ValueError):
        convert_prepare_response(data)


def test_validated_answer_provenance():
    answers = [{
        "scope": SAVING,
        "field": "term_months",
        "value": 24,
        "question_id": "question_01",
    }]

    req, data = execution(
        observations=[],
        answers=answers,
    )

    response = convert_prepare_response(data)

    row = next(
        item for item in response["resolved_information"]
        if item["field"] == "term_months"
    )

    assert row["source"] == "user_confirmation"
    assert row["source_ref"] == "question_01"

    decode_response(
        req,
        response,
        Validator(),
        validated_answers=answers,
    )


def test_prior_session_provenance():
    known = [{
        "scope": SAVING,
        "field": "term_months",
        "value": 24,
        "source": "validated_session",
        "source_ref": "previous_turn",
    }]

    req, data = execution(
        observations=[],
        known=known,
    )

    response = convert_prepare_response(data)

    decoded = decode_response(
        req,
        response,
        Validator(),
        prior_information={
            (SAVING, "term_months"): {
                "value": 24,
                "source": "user_reported",
                "source_turn_id": "previous_turn",
                "quote": "24개월",
            }
        },
    )

    assert decoded["resolved"][
        SAVING, "term_months"
    ]["value"] == 24


def test_no_fabricated_save_receipts():
    _, data = execution()

    response = convert_prepare_response(data)

    assert response["profile_updates"] == []


def test_memory_not_connected():
    _, data = execution()

    data["converted_request"]["memory_scopes"] = [
        {"scope": SAVING}
    ]

    with pytest.raises(ValueError):
        convert_prepare_response(data)


def test_input_not_mutated():
    _, data = execution()

    original = deepcopy(data)

    convert_prepare_response(data)

    assert data == original
