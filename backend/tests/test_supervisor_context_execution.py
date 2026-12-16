from copy import deepcopy
from datetime import date
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.supervisor.services.unified_context_adapter import (
    execute_supervisor_context,
)
from agent.supervisor.context.profile.profile_contract import (
    prepare_request,
)
from agent.supervisor.testing.regression.test_profile_prepare_contract import (
    request,
    SAVING,
)


OWNER = uuid4()
AS_OF = date(2026, 12, 16)
TEXT = "매달 50만원씩 24개월 적금 추천"


def wire():
    req = prepare_request(
        request(
            "saving_recommendation",
            q=TEXT,
        )
    )

    req["objectives"][0]["quote"] = TEXT

    return req


@pytest.fixture
def agent():
    service = MagicMock()
    service.user_id = OWNER

    def prepare(internal_request, **kwargs):
        from agent.profile.prepare_context import (
            prepare_context,
        )

        return prepare_context(
            internal_request,
            observations=[
                *kwargs["prior_observations"],
                *kwargs["answer_observations"],
            ],
            get_profile_fields=lambda fields: {
                "financial_profile": {
                    "monthly_net_income_krw": None,
                }
            },
            memory_service=MagicMock(),
            authenticated_user_id=str(OWNER),
            as_of=AS_OF,
        )

    service.prepare_context.side_effect = prepare

    return service


def execute(agent, req=None, **kwargs):
    req = wire() if req is None else req

    options = {
        "authenticated_user_id": OWNER,
        "user_text": TEXT,
        "turn_id": req["turn_id"],
        "consultation_id": req["consultation_id"],
        "as_of": AS_OF,
    }

    options.update(kwargs)

    return execute_supervisor_context(
        agent,
        req,
        **options,
    )


def test_agent_called_once(agent):
    execute(agent)

    agent.prepare_context.assert_called_once()


def test_scoped_information_forwarded(agent):
    execute(agent)

    observations = agent.prepare_context.call_args.kwargs[
        "prior_observations"
    ]

    values = {
        row["field"]: row["value"]
        for row in observations
    }

    assert values["term_months"] == 24
    assert values["monthly_contribution_krw"] == 500000


def test_scoped_information_preserves_provenance(agent):
    execute(agent)

    observations = agent.prepare_context.call_args.kwargs[
        "prior_observations"
    ]

    assert observations

    assert all(
        row["quote"] in TEXT
        for row in observations
    )


def test_internal_result_contains_scoped_information(agent):
    result = execute(agent)["internal_result"]

    available = {
        row["field"]: row["value"]
        for row in result["resolved_information"]
        if row["status"] == "available"
    }

    assert available["term_months"] == 24
    assert available["monthly_contribution_krw"] == 500000


def test_existing_information_forwarded(agent):
    req = wire()

    req["known_information"] = [{
        "scope": SAVING,
        "field": "term_months",
        "value": 24,
        "source": "validated_session",
        "source_ref": "previous_turn",
    }]

    execute(agent, req)

    observations = agent.prepare_context.call_args.kwargs[
        "prior_observations"
    ]

    assert any(
        row.get("source_ref") == "previous_turn"
        for row in observations
    )


def test_validated_answer_forwarded(agent):
    req = wire()

    req["validated_answers"] = [{
        "scope": SAVING,
        "field": "term_months",
        "value": 24,
        "question_id": "question_01",
    }]

    execute(agent, req)

    answers = agent.prepare_context.call_args.kwargs[
        "answer_observations"
    ]

    assert len(answers) == 1
    assert answers[0]["value"] == 24
    assert answers[0]["source_ref"] == "question_01"


def test_owner_mismatch(agent):
    with pytest.raises(ValueError):
        execute(
            agent,
            authenticated_user_id=uuid4(),
        )

    agent.prepare_context.assert_not_called()


def test_turn_mismatch(agent):
    with pytest.raises(ValueError):
        execute(agent, turn_id="wrong_turn")

    agent.prepare_context.assert_not_called()


def test_consultation_mismatch(agent):
    with pytest.raises(ValueError):
        execute(
            agent,
            consultation_id="wrong_consultation",
        )

    agent.prepare_context.assert_not_called()


def test_message_mismatch(agent):
    with pytest.raises(ValueError):
        execute(agent, user_text="다른 사용자 입력")

    agent.prepare_context.assert_not_called()


def test_user_identity_injection(agent):
    req = wire()
    req["user_id"] = str(uuid4())

    with pytest.raises(ValueError):
        execute(agent, req)

    agent.prepare_context.assert_not_called()


def test_memory_not_executed_yet(agent):
    result = execute(agent)

    assert result["internal_result"]["memory"][
        "retrieval_status"
    ] == "not_requested"


def test_input_not_mutated(agent):
    req = wire()
    original = deepcopy(req)

    execute(agent, req)

    assert req == original


def test_invalid_agent_result_rejected(agent):
    agent.prepare_context.side_effect = None
    agent.prepare_context.return_value = {
        "status": "unknown",
    }

    with pytest.raises(ValueError):
        execute(agent)
