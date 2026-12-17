from copy import deepcopy
from datetime import date
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.supervisor.services.ports import SupervisorPorts
from agent.supervisor.services.unified_context_adapter import (
    bind_supervisor_context_port,
)


OWNER = uuid4()
AS_OF = date(2026, 12, 16)

TEXT = "매달 50만원씩 24개월 적금 추천"


@pytest.fixture
def agent():
    service = MagicMock()
    service.user_id = OWNER
    return service


def bind(agent, **kwargs):
    options = {
        "authenticated_user_id": OWNER,
        "user_text": TEXT,
        "turn_id": "turn_01",
        "consultation_id": "consultation_01",
        "as_of": AS_OF,
    }

    options.update(kwargs)

    return bind_supervisor_context_port(
        agent,
        **options,
    )


def test_port_is_callable(agent):
    assert callable(bind(agent))


def test_supervisor_port_injection(agent):
    port = bind(agent)

    ports = SupervisorPorts(
        prepare_context=port,
    )

    assert ports.prepare_context is port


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


def test_execution_and_response_connected(
    agent,
    monkeypatch,
):
    execution = {"internal_result": {}}

    response = {
        "contract_version": "profile.prepare_context.v1",
        "status": "ready",
    }

    execute = MagicMock(return_value=execution)
    convert = MagicMock(return_value=response)

    monkeypatch.setattr(
        "agent.supervisor.services.unified_context_adapter."
        "execute_supervisor_context",
        execute,
    )

    monkeypatch.setattr(
        "agent.profile.supervisor_response_adapter."
        "convert_prepare_response",
        convert,
    )

    port = bind(agent)

    request = {"operation": "prepare_context"}

    assert port(request) == response

    execute.assert_called_once()
    convert.assert_called_once_with(execution)

    assert execute.call_args.kwargs[
        "authenticated_user_id"
    ] == OWNER

    assert execute.call_args.kwargs[
        "turn_id"
    ] == "turn_01"


def test_request_is_copied(agent, monkeypatch):
    def execute(service, request, **kwargs):
        request["operation"] = "modified"
        return {}

    monkeypatch.setattr(
        "agent.supervisor.services.unified_context_adapter."
        "execute_supervisor_context",
        execute,
    )

    monkeypatch.setattr(
        "agent.profile.supervisor_response_adapter."
        "convert_prepare_response",
        lambda result: {},
    )

    request = {"operation": "prepare_context"}
    original = deepcopy(request)

    bind(agent)(request)

    assert request == original


def test_execution_failure_not_hidden(agent, monkeypatch):
    execute = MagicMock(
        side_effect=ValueError("Invalid request")
    )

    monkeypatch.setattr(
        "agent.supervisor.services.unified_context_adapter."
        "execute_supervisor_context",
        execute,
    )

    with pytest.raises(ValueError):
        bind(agent)({})
