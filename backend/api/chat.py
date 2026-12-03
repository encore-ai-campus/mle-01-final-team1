from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.auth import get_current_user
from agent.workflow import build_workflow
from agent.node_agents.fund_agent.fund_agent_main import build_finance_bindings
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.tools.integration import bind_authenticated_ports
from agent.supervisor.runtime import make_input, as_jsonable

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)


@router.post("")
def chat(
    body: ChatRequest,
    current_user=Depends(get_current_user),
):
    try:
        user_id = UUID(str(current_user["user_id"]))

        def supervisor_factory():
            return Supervisor(
                ports=bind_authenticated_ports(
                    authenticated_user_id=user_id
                )
            )

        workflow = build_workflow(
            supervisor_factory=supervisor_factory,
            agents=build_finance_bindings(),
            complete=True,
        )

        state = make_input(None, body.message)
        result = workflow.invoke(state)
        report = result.get("workflow_report") or {}

        return {
            "status": report.get("status") or result.get("phase"),
            "response": as_jsonable(report.get("response")),
            "error_message": (
                report.get("message")
                if report.get("status") == "failed"
                else None
            ),
            "consultation_id": result.get("consultation_id"),
            "final_advice": as_jsonable(result.get("final_advice")),
            "post_response": as_jsonable(result.get("post_response")),
            "pending_input": as_jsonable(result.get("pending_input") or []),
            "basic_profile_changes": as_jsonable(
                result.get("basic_profile_changes") or []
            ),
            "financial_profile_changes": as_jsonable(
                result.get("financial_profile_changes") or []
            ),
        }

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))