from datetime import date
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.supervisor.tools.ports import SupervisorPorts
from agent.supervisor.services.unified_context_adapter import (
    bind_unified_context_port,
)


OWNER = uuid4()
AS_OF = date(2026, 12, 16)


def request():
    return {
        "operation": "prepare_context",
        "consultation_purpose": "적금 상담",
        "information_requests": [],
        "memory_policy": "none",
    }


def result():
    return {
        "status": "ready",
        "resolved_information": [],
        "profile_updates": [],
        "missing_required_fields": [],
        "pending_questions": [],
        "memory": {
            "retrieval_status": "not_requested",
            "retrieved_memories": [],
        },
    }


@pytest.fixture
def agent():
    service = MagicMock()
    service.user_id = OWNER
    service.prepare_context.return_value = result()
    return service


def bind(agent, **kwargs):
    return bind_unified_context_port(
        agent,
        **{
            "authenticated_user_id": OWNER,
            "user_text": "적금 추천해 주세요.",
            "turn_id": "turn_01",
            "consultation_id": "consultation_01",
            "as_of": AS_OF,
            **kwargs,
        }
    )


def test_default_port():
    ports = SupervisorPorts()

    assert ports.prepare_context is None


def test_port_injection(agent):
    port = bind(agent)

    ports = SupervisorPorts(
        prepare_context=port,
    )

    assert ports.prepare_context is port


def test_prepare_context_call(agent):
    port = bind(agent)

    assert port(request()) == result()

    agent.prepare_context.assert_called_once()


def test_trusted_context_forwarded(agent):
    port = bind(agent)

    port(request())

    args = agent.prepare_context.call_args.kwargs

    assert args["user_text"] == "적금 추천해 주세요."
    assert args["turn_id"] == "turn_01"
    assert args["consultation_id"] == "consultation_01"
    assert args["as_of"] == AS_OF


def test_owner_mismatch(agent):
    with pytest.raises(ValueError):
        bind(
            agent,
            authenticated_user_id=uuid4(),
        )


def test_invalid_owner_type(agent):
    with pytest.raises(ValueError):
        bind(
            agent,
            authenticated_user_id=str(OWNER),
        )


@pytest.mark.parametrize("field", [
    "user_text",
    "turn_id",
    "consultation_id",
])
def test_invalid_context_identity(agent, field):
    with pytest.raises(ValueError):
        bind(agent, **{field: ""})


def test_invalid_reference_date(agent):
    with pytest.raises(ValueError):
        bind(agent, as_of="2026-12-16")


def test_invalid_request(agent):
    port = bind(agent)

    with pytest.raises(ValueError):
        port({})

    agent.prepare_context.assert_not_called()


def test_user_id_injection_rejected(agent):
    port = bind(agent)

    req = request()
    req["user_id"] = str(uuid4())

    with pytest.raises(ValueError):
        port(req)

    agent.prepare_context.assert_not_called()


def test_invalid_result_rejected(agent):
    agent.prepare_context.return_value = {
        "status": "unknown",
    }

    port = bind(agent)

    with pytest.raises(ValueError):
        port(request())


def test_prior_observations_forwarded(agent):
    prior = [{
        "field": "financial_profile.monthly_net_income_krw",
        "scope": {"scope_type": "global"},
        "status": "available",
        "source": "current_consultation",
        "value": 3000000,
    }]

    port = bind(
        agent,
        prior_observations=prior,
    )

    port(request())

    assert agent.prepare_context.call_args.kwargs[
        "prior_observations"
    ] == prior


def test_bound_observations_are_copied(agent):
    prior = [{
        "field": "financial_profile.monthly_net_income_krw",
        "scope": {"scope_type": "global"},
        "status": "available",
        "source": "current_consultation",
        "value": 3000000,
    }]

    port = bind(
        agent,
        prior_observations=prior,
    )

    prior[0]["value"] = 9999999

    port(request())

    assert agent.prepare_context.call_args.kwargs[
        "prior_observations"
    ][0]["value"] == 3000000

