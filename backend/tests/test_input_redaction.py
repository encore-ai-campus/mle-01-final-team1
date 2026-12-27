import json
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.nodes.input_redaction import mask_sensitive_input
from agent.supervisor.tools.ports import SupervisorPorts
from api import chat as chat_api
from api.consultation_sessions import ConsultationSessions


@pytest.mark.parametrize(("secret", "message"), [
    ("990101-1234567", "제 주민번호는 990101-1234567이고 적금 추천해줘"),
    ("010-2345-6789", "연락처는 010-2345-6789이고 월 30만원 저축합니다."),
    ("1234-5678-9012-3456", "카드번호 1234-5678-9012-3456이며 예금 상담해주세요."),
    ("saving@example.test", "메일 saving@example.test이고 월 30만원 저축합니다."),
    ("sk-synthetic-secret-123456789", "API 키: sk-synthetic-secret-123456789 적금 질문이에요."),
    ("123-456-789012", "계좌번호: 123-456-789012이고 저축 상담 부탁해요."),
])
def test_masks_identifiers_and_keeps_financial_question(secret, message):
    masked = mask_sensitive_input(message)
    assert secret not in masked
    assert "[민감정보 삭제]" in masked
    assert "적금" in masked or "저축" in masked or "예금" in masked


@pytest.mark.parametrize("endpoint", ["/api/chat", "/api/chat/stream"])
def test_request_is_redacted_before_tracing_graph_and_session(endpoint, monkeypatch, caplog):
    app = FastAPI()
    app.include_router(chat_api.router)
    owner = str(uuid4())
    app.dependency_overrides[chat_api.get_current_user] = lambda: {"user_id": owner}
    sessions = ConsultationSessions()
    monkeypatch.setattr(chat_api, "sessions", sessions)
    monkeypatch.setattr(chat_api, "bind_authenticated_ports", lambda **_: SupervisorPorts())
    observed = []

    def consultation(state, **kwargs):
        observed.append(json.dumps(state, ensure_ascii=False, default=str))
        return {
            **state,
            "workflow_report": {
                "status": "waiting_for_user",
                "response": {"answer": "저축 기간을 알려주세요.", "questions": []},
            },
        }

    monkeypatch.setattr(chat_api, "invoke_consultation", consultation)
    secret = "990101-1234567"
    with TestClient(app) as client:
        response = client.post(endpoint, json={"message": f"제 주민번호는 {secret}이고 적금 추천해줘"})
    assert response.status_code == 200
    assert observed
    assert secret not in observed[0]
    assert "[민감정보 삭제]" in observed[0]
    assert secret not in response.text
    assert secret not in caplog.text
    assert secret not in repr(sessions._sessions)


@pytest.mark.parametrize("endpoint", ["/api/chat", "/api/chat/stream"])
def test_redaction_failure_does_not_start_consultation(endpoint, monkeypatch, caplog):
    app = FastAPI()
    app.include_router(chat_api.router)
    app.dependency_overrides[chat_api.get_current_user] = lambda: {"user_id": str(uuid4())}

    def failure(body):
        raise ValueError("synthetic-private-value")

    monkeypatch.setattr(chat_api, "mask_consultation_request", failure)
    with TestClient(app) as client:
        response = client.post(endpoint, json={"message": "적금 상담"})
    assert response.status_code == 503
    assert "synthetic-private-value" not in response.text
    assert "synthetic-private-value" not in caplog.text



def test_structured_values_are_masked_without_mutating_original():
    body = chat_api.ChatRequest(
        message="저축 상담",
        answers={"q1": {"account_number": 123456789012, "note": "제 번호는 010-2345-6789"}},
    )
    safe = chat_api.mask_consultation_request(body)
    assert safe.answers["q1"]["account_number"] == "[민감정보 삭제]"
    assert "010-2345-6789" not in safe.answers["q1"]["note"]
    assert body.answers["q1"]["account_number"] == 123456789012
