from copy import deepcopy
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

import api.chat as chat_module
import agent.memory.consultation_memory_service as memory_module

from tests.test_memory_candidate_adapter import (
    consultation,
    response,
)


@pytest.fixture
def runtime(monkeypatch):
    owner = uuid4()

    result = consultation()
    result["workflow_report"]["response"] = response()

    persist = MagicMock(
        return_value={"status": "saved"}
    )

    commit = MagicMock()

    monkeypatch.setattr(
        chat_module,
        "bind_authenticated_ports",
        lambda **kwargs: None,
    )

    monkeypatch.setattr(
        chat_module,
        "prepare_turn",
        lambda *args, **kwargs: (
            {"pending_input": []}, {}
        ),
    )

    monkeypatch.setattr(
        chat_module,
        "invoke_consultation",
        lambda *args, **kwargs: deepcopy(result),
    )

    monkeypatch.setattr(
        chat_module,
        "commit_turn",
        commit,
    )

    monkeypatch.setattr(
        chat_module,
        "finish_turn",
        lambda *args, **kwargs: None,
    )

    monkeypatch.setattr(
        memory_module,
        "persist_completed_consultation",
        persist,
    )

    chat_module.sessions._sessions.clear()

    yield owner, result, persist, commit

    chat_module.sessions._sessions.clear()


def invoke(owner):
    return chat_module.chat(
        chat_module.ChatRequest(
            message="Recommend a savings product",
            request_profile_confirmation=False,
        ),
        current_user={"user_id": str(owner)},
    )


@pytest.mark.parametrize("status", [
    "completed",
    "partial",
])
def test_verified_response_calls_memory(runtime, status):
    owner, result, persist, commit = runtime

    result["workflow_report"]["status"] = status

    envelope = invoke(owner)

    assert envelope["status"] == status

    commit.assert_called_once()
    persist.assert_called_once()

    assert persist.call_args.kwargs[
        "authenticated_user_id"
    ] == owner


def test_failed_consultation_skips_memory(runtime):
    owner, result, persist, commit = runtime

    result["workflow_report"]["status"] = "failed"

    envelope = invoke(owner)

    assert envelope["status"] == "failed"

    persist.assert_not_called()


def test_unverified_advice_skips_memory(runtime):
    owner, result, persist, commit = runtime

    result["final_advice"]["validation"] = "failed"

    envelope = invoke(owner)

    assert envelope["status"] == "failed"

    persist.assert_not_called()


def test_waiting_for_user_skips_memory(runtime):
    owner, result, persist, commit = runtime

    result["workflow_report"]["status"] = (
        "waiting_for_user"
    )

    envelope = invoke(owner)

    assert envelope["status"] == "waiting_for_user"

    persist.assert_not_called()


@pytest.mark.parametrize("status", [
    "failed",
    "partial",
    "skipped",
    "access_denied",
])
def test_memory_status_preserves_response(runtime, status):
    owner, result, persist, commit = runtime

    persist.return_value = {"status": status}

    envelope = invoke(owner)

    assert envelope["status"] == "completed"
    assert envelope["response"]["answer"] == response()["answer"]

    persist.assert_called_once()


def test_memory_exception_preserves_response(runtime):
    owner, result, persist, commit = runtime

    persist.side_effect = RuntimeError(
        "Memory unavailable"
    )

    envelope = invoke(owner)

    assert envelope["status"] == "completed"
    assert envelope["response"]["answer"] == response()["answer"]


def test_commit_failure_skips_memory(runtime):
    owner, result, persist, commit = runtime

    commit.side_effect = RuntimeError(
        "Session commit failed"
    )

    envelope = invoke(owner)

    assert envelope["status"] == "failed"

    persist.assert_not_called()


def test_memory_runs_after_commit(runtime):
    owner, result, persist, commit = runtime

    calls = []

    commit.side_effect = lambda *args, **kwargs: (
        calls.append("commit")
    )

    def save(*args, **kwargs):
        calls.append("memory")
        return {"status": "saved"}

    persist.side_effect = save

    envelope = invoke(owner)

    assert envelope["status"] == "completed"
    assert calls == ["commit", "memory"]


def test_summary_read_does_not_record_a_consultation(runtime):
    owner, result, persist, commit = runtime
    result.clear()
    result.update(phase='completed', workflow_report={
        'status': 'completed', 'summary_recall': 'found', 'financial_advice_available': False,
        'guardrails': {'output': {'status': 'pass'}},
        'response': {'schema_version': 'consultation.v1', 'answer': '상담 목적: 여행 경비'},
    })
    envelope = invoke(owner)
    assert envelope['status'] == 'completed'
    assert envelope['final_advice'] is None
    assert envelope['response']['answer'] == '상담 목적: 여행 경비'
    persist.assert_not_called()
