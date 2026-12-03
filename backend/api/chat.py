from uuid import UUID
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.auth import get_current_user
from api.consultation_sessions import sessions, SessionError
from agent.execution_policy import ExecutionBudget
from agent.runtime import invoke_consultation
from agent.supervisor.tools.integration import bind_authenticated_ports
from agent.supervisor.runtime import make_input, as_jsonable

router = APIRouter(prefix="/api/chat", tags=["chat"])
logger = logging.getLogger(__name__)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=6000)
    consultation_id: str | None = Field(default=None, pattern=r"^consultation_[0-9a-f]{32}$")


def _failure_response(message):
    return {"schema_version": "consultation.v1", "answer": message,
            "questions": [], "candidate_cards": [], "comparisons": [], "dashboard": None}


def response_envelope(result, budget):
    """Public status and Renderer contract, never raw WorkflowState or internal diagnostics."""
    report = result.get("workflow_report") or {}
    status = report.get("status")
    response = report.get("response")
    advice = result.get("final_advice")
    execution = budget.report()
    error_code = None
    if (status not in {"completed", "partial", "waiting_for_user"} or not isinstance(response, dict)
            or not isinstance(response.get("answer"), str) or not response["answer"].strip()
            or (status in {"completed", "partial"} and (not isinstance(advice, dict) or advice.get("validation") != "passed"))):
        status = "failed"
        error_code = execution.get("budget_error") or "VERIFIED_RESPONSE_UNAVAILABLE"
        message = ("상담 처리 한도에 도달하여 검증된 답변을 완성하지 못했습니다. 질문을 나누어 다시 시도해 주세요."
                   if error_code in {"DEADLINE_EXCEEDED", "LLM_BUDGET_EXCEEDED"}
                   else "검증된 상담 결과를 생성하지 못했습니다. 잠시 후 다시 시도해 주세요.")
        response = _failure_response(message)
        advice = None
    elif status == "waiting_for_user":
        advice = None
    # Keep legacy clients functional without requiring them to parse final_advice.summary/sections.
    post = {"answer": response["answer"]}
    return {"consultation_id": result.get("consultation_id"), "status": status,
            "error_code": error_code, "response": as_jsonable(response),
            "final_advice": as_jsonable(advice), "post_response": post,
            "pending_input": as_jsonable(result.get("pending_input") or []) if status != "failed" else [],
            "basic_profile_changes": as_jsonable(result.get("basic_profile_changes") or []) if status == "waiting_for_user" else [],
            "financial_profile_changes": as_jsonable(result.get("financial_profile_changes") or []) if status == "waiting_for_user" else [],
            "execution": execution}


@router.post("")
def chat(body: ChatRequest, current_user=Depends(get_current_user)):
    question = body.message.strip()
    if not question:
        raise HTTPException(status_code=400, detail="질문을 입력해 주세요.")
    try:
        user_id = UUID(str(current_user["user_id"]))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=401, detail="로그인 정보를 확인해 주세요.") from None
    try:
        with sessions.checkout(str(user_id), body.consultation_id) as session:
            budget = ExecutionBudget.from_env()
            try:
                ports = bind_authenticated_ports(authenticated_user_id=user_id, load_advice_snapshot=session.load_advice)
                state = make_input(session.input_state(), question)
                result = invoke_consultation(state, ports=ports, budget=budget)
                envelope = response_envelope(result, budget)
                envelope["consultation_id"] = session.consultation_id
            except Exception as exc:
                # Safe error type only. No DB connection info, API key, raw state or prompts.
                logger.warning("Consultation failed: %s", type(exc).__name__)
                envelope = response_envelope({"consultation_id": session.consultation_id}, budget)
            if envelope["status"] in {"completed", "partial", "waiting_for_user"}:
                session.commit(question, result, envelope["response"])
            elif envelope["status"] == "failed":
                logger.warning("Consultation response unavailable: %s", envelope["error_code"])
            return envelope
    except SessionError as exc:
        detail = {"CONSULTATION_BUSY": "이 상담의 다른 요청이 처리 중입니다.",
                  "CONSULTATION_CAPACITY": "현재 상담 요청이 많습니다. 잠시 후 다시 시도해 주세요."}.get(str(exc), "상담이 만료되었거나 사용할 수 없습니다. 새 대화를 시작해 주세요.")
        raise HTTPException(status_code=409, detail=detail) from None
