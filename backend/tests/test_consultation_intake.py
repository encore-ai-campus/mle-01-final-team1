from __future__ import annotations

import importlib.util
from uuid import uuid4

import pytest

from api import input_confirmation


QUESTION = (
    "저는 29세 직장인이고 중소기업에 취업한 지 18개월 됐어요. "
    "세후 월급은 280만 원이고 자동차 구매를 위해 2,000만 원을 "
    "3년 안에 모으고 싶어요. 매달 40만 원씩 저축하고 현재 모아둔 돈은 "
    "300만 원인데 적금 추천해줘."
)


def test_profile_statement_without_request_keeps_ambiguous_salary_out_of_db():
    statement = (
        "곧 독립을 준비 중인데 월급 280만원이고 매달 120만원 정도 저축하고 있어요. "
        "모아둔 돈은 800만원이에요."
    )
    confirmation = input_confirmation.build_input_confirmation(statement, "turn_1")
    assert confirmation is not None
    assert confirmation["fields"]["reported_monthly_income_krw"] == 2_800_000
    assert confirmation["fields"]["monthly_contribution_krw"] == 1_200_000
    assert confirmation["save_consent_required"] is False
    assert not confirmation["profile_candidates"]


def test_first_chat_question_returns_confirmation_for_ambiguous_salary(monkeypatch):
    import api.chat as chat_module

    statement = (
        "곧 독립을 준비 중인데 월급 280만원이고 매달 120만원 정도 저축하고 있어요. "
        "모아둔 돈은 800만원이에요."
    )
    monkeypatch.setattr(chat_module, "bind_authenticated_ports", lambda **_: None)
    monkeypatch.setattr(
        chat_module,
        "invoke_consultation",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("confirmation must be returned before consultation")
        ),
    )
    chat_module.sessions._sessions.clear()
    response = chat_module.chat(
        chat_module.ChatRequest(message=statement, request_profile_confirmation=True),
        current_user={"user_id": str(uuid4())},
    )
    assert response["status"] == "waiting_for_user"
    assert response["response"]["input_confirmation"]["fields"]["reported_monthly_income_krw"] == 2_800_000


def test_first_chat_question_always_returns_confirmation_even_without_profile_fields(monkeypatch):
    import api.chat as chat_module
    from agent.graph.observability import ObservationRun

    monkeypatch.setattr(chat_module, "bind_authenticated_ports", lambda **_: None)
    chat_module.sessions._sessions.clear()
    events = []
    response = chat_module._chat_impl(
        chat_module.ChatRequest(message="금리 높은 적금 추천해줘", request_profile_confirmation=True),
        current_user={"user_id": str(uuid4())},
        observation=ObservationRun(events.append),
    )
    assert response["status"] == "waiting_for_user"
    assert response["response"]["input_confirmation"]["fields"] == {}
    assert [(event["event"], event.get("agent")) for event in events] == [
        ("agent.started", "profile"), ("agent.completed", "profile"),
    ]


def test_profile_intake_failure_still_returns_confirmation_without_save(monkeypatch):
    import api.chat as chat_module

    def unavailable(**_):
        raise RuntimeError("profile unavailable")

    monkeypatch.setattr(chat_module, "bind_authenticated_ports", unavailable)
    chat_module.sessions._sessions.clear()
    response = chat_module.chat(
        chat_module.ChatRequest(message=QUESTION, request_profile_confirmation=True),
        current_user={"user_id": str(uuid4())},
    )
    confirmation = response["response"]["input_confirmation"]
    assert response["status"] == "waiting_for_user"
    assert confirmation["save_consent_required"] is False
    assert confirmation["profile_candidates"] == []


def _confirmation() -> dict:
    result = input_confirmation.build_input_confirmation(QUESTION, "turn_1")
    assert result is not None
    return result


def test_age_is_never_mapped_to_birth_date():
    confirmation = _confirmation()
    classify = getattr(input_confirmation, "classify_confirmation_fields", None)
    assert callable(classify)

    classified = classify(confirmation["fields"])
    fields = {
        item["field"]
        for item in classified["profile_candidates"] + classified["consultation_only"]
    }

    assert "age" in fields
    assert "birth_date" not in fields
    assert all(item["field"] != "birth_date" for item in classified["profile_candidates"])


def test_planned_and_current_savings_are_consultation_only():
    confirmation = _confirmation()
    classify = getattr(input_confirmation, "classify_confirmation_fields", None)
    assert callable(classify)

    classified = classify(confirmation["fields"])
    consultation = {
        item["field"]: item for item in classified["consultation_only"]
    }

    assert consultation["monthly_contribution_krw"]["approval_supported"] is False
    assert consultation["initial_savings_krw"]["approval_supported"] is False
    assert "monthly_contribution_krw" not in {
        item["field"] for item in classified["profile_candidates"]
    }
    assert "initial_savings_krw" not in {
        item["field"] for item in classified["profile_candidates"]
    }


def test_chat_approval_candidates_are_limited_to_supported_scalar_profile_fields():
    confirmation = _confirmation()
    classify = getattr(input_confirmation, "classify_confirmation_fields", None)
    assert callable(classify)

    classified = classify(confirmation["fields"])
    candidates = {
        item["field"]: item for item in classified["profile_candidates"]
    }

    assert candidates["monthly_net_income_krw"]["db_field"] is True
    assert candidates["monthly_net_income_krw"]["approval_supported"] is True
    assert candidates["employment_status"]["approval_supported"] is True
    assert "age" not in candidates
    assert "term_months" not in candidates
    assert "goal_amount_krw" not in candidates


def test_supported_current_profile_fields_are_approval_candidates():
    classified = input_confirmation.classify_confirmation_fields({
        "monthly_net_income_krw": 2_800_000,
        "employment_status": "employed",
        "region_sido": "서울특별시",
        "region_sigungu": "강남구",
        "household_size": 1,
    })

    candidates = {
        item["field"]: item for item in classified["profile_candidates"]
    }

    assert set(candidates) == {
        "monthly_net_income_krw",
        "employment_status",
        "region_sido",
        "region_sigungu",
        "household_size",
    }
    assert all(item["approval_supported"] is True for item in candidates.values())


def test_confirmed_profile_fields_use_profile_approval_service(monkeypatch):
    import api.consultation_intake as intake_module

    calls = []

    class FakeApprovalService:
        def __init__(self, authenticated_user_id):
            calls.append(("init", authenticated_user_id))

        def approve_confirmed_profile_fields(self, candidates):
            calls.append(("approve", candidates))
            return {"status": "approved", "fields": [item["field"] for item in candidates]}

    monkeypatch.setattr(intake_module, "ProfileApprovalService", FakeApprovalService, raising=False)

    save = getattr(intake_module, "save_confirmed_profile_fields", None)
    assert callable(save)

    user_id = uuid4()
    result = save(
        {
            "profile_candidates": [
                {
                    "field": "monthly_net_income_krw",
                    "value": 2_800_000,
                    "approval_supported": True,
                },
                {
                    "field": "employment_status",
                    "value": "employed",
                    "approval_supported": True,
                },
            ]
        },
        authenticated_user_id=user_id,
    )

    assert result["status"] == "approved"
    assert calls == [
        ("init", user_id),
        ("approve", [
            {
                "field": "monthly_net_income_krw",
                "value": 2_800_000,
                "approval_supported": True,
            },
            {
                "field": "employment_status",
                "value": "employed",
                "approval_supported": True,
            },
        ]),
    ]


def test_intake_uses_supervisor_profile_tool_and_ask_user():
    spec = importlib.util.find_spec("api.consultation_intake")
    assert spec is not None

    from agent.profile.profile_agent import run_profile_agent
    from agent.supervisor.tools.ports import SupervisorPorts
    from api.consultation_intake import prepare_consultation_confirmation

    calls = []

    def profile_agent(request):
        calls.append(request)
        return run_profile_agent(request)

    result = prepare_consultation_confirmation(
        QUESTION,
        turn_id="turn_1",
        ports=SupervisorPorts(profile_agent=profile_agent),
    )

    assert result["status"] == "waiting_for_user"
    assert result["pending_input"][0]["target"] == "supervisor"
    assert result["pending_input"][0]["fields"] == ["consultation_inputs"]
    assert result["confirmation"]["save_consent_required"] is True
    assert {
        item["field"] for item in result["confirmation"]["profile_candidates"]
    } >= {"monthly_net_income_krw", "employment_status"}
    assert len(calls) == 1
    assert calls[0]["operation"] == "prepare"
    assert calls[0]["is_temporary"] is True
    assert calls[0]["change_requested"] is False


def test_profile_agent_conflict_removes_profile_candidate():
    from api.consultation_intake import _apply_profile_agent_classification

    confirmation = _confirmation()
    result = _apply_profile_agent_classification(
        confirmation,
        [{
            "output": {
                "observation": {
                    "name": "profile_agent",
                    "result": {
                        "profile": {
                            "financial_profile": {
                                "monthly_net_income_krw": 2_700_000,
                            },
                        },
                    },
                },
            },
        }],
    )

    assert all(
        item["field"] != "monthly_net_income_krw"
        for item in result["profile_candidates"]
    )
    assert any(
        item["field"] == "monthly_net_income_krw"
        for item in result["consultation_only"]
    )
    assert result["save_consent_required"] is True


def test_chat_waits_for_supervisor_confirmation_before_workflow(monkeypatch):
    import api.chat as chat_module
    from agent.supervisor.tools.ports import SupervisorPorts

    user_id = uuid4()
    question = QUESTION
    coordinator_calls = []
    workflow_calls = []

    confirmation = {
        "type": "consultation_inputs",
        "original_question": question,
        "fields": {"age": 29, "monthly_net_income_krw": 2_800_000},
        "labels": {"age": "나이", "monthly_net_income_krw": "세후 월급"},
        "profile_candidates": [{
            "field": "monthly_net_income_krw",
            "value": 2_800_000,
            "label": "세후 월급",
            "db_field": True,
            "db_path": "financial_profile.monthly_net_income_krw",
            "approval_supported": True,
            "reason": "지원",
        }],
        "consultation_only": [{
            "field": "age",
            "value": 29,
            "label": "나이",
            "db_field": False,
            "db_path": None,
            "approval_supported": False,
            "reason": "상담 전용",
        }],
        "save_consent_required": True,
        "confirmed": False,
    }

    def coordinator(question, *, turn_id, ports):
        coordinator_calls.append((question, turn_id, ports))
        return {
            "status": "waiting_for_user",
            "confirmation": confirmation,
            "pending_input": [{
                "id": "ask_01",
                "question": "확인할까요?",
                "fields": ["consultation_inputs"],
                "target": "supervisor",
                "status": "pending",
            }],
        }

    monkeypatch.setattr(chat_module, "prepare_consultation_confirmation", coordinator)
    monkeypatch.setattr(chat_module, "bind_authenticated_ports", lambda **_: SupervisorPorts())
    saved_confirmations = []
    monkeypatch.setattr(
        chat_module,
        "save_confirmed_profile_fields",
        lambda confirmation, *, authenticated_user_id: saved_confirmations.append(
            (confirmation, authenticated_user_id)
        ) or {"status": "approved", "fields": ["monthly_net_income_krw"]},
    )
    monkeypatch.setattr(
        chat_module,
        "invoke_consultation",
        lambda *args, **kwargs: workflow_calls.append(args) or (_ for _ in ()).throw(
            AssertionError("workflow must not run before confirmation")
        ),
    )
    monkeypatch.setattr(chat_module, "finish_turn", lambda *args, **kwargs: None)

    chat_module.sessions._sessions.clear()
    first = chat_module.chat(
        chat_module.ChatRequest(message=question, request_profile_confirmation=True),
        current_user={"user_id": str(user_id)},
    )

    assert first["status"] == "waiting_for_user"
    assert first["response"]["input_confirmation"]["profile_candidates"]
    assert first["response"]["input_confirmation"]["consultation_only"]
    assert not workflow_calls
    assert coordinator_calls and coordinator_calls[0][0] == question

    seen_questions = []

    def prepare_turn(session, question, **kwargs):
        seen_questions.append(question)
        return ({"phase": "planning", "pending_input": []}, {})

    monkeypatch.setattr(chat_module, "prepare_turn", prepare_turn)
    monkeypatch.setattr(
        chat_module,
        "invoke_consultation",
        lambda state, **kwargs: {
            "workflow_report": {
                "status": "completed",
                "response": {
                    "answer": "상담을 시작했습니다.",
                    "candidate_cards": [],
                    "comparisons": [],
                    "dashboard": None,
                },
            },
            "final_advice": {"validation": "passed", "advice_id": "advice_1"},
        },
    )

    second = chat_module.chat(
        chat_module.ChatRequest(
            message="공격자가 바꾼 질문",
            consultation_id=first["consultation_id"],
            confirmation_action="confirm",
        ),
        current_user={"user_id": str(user_id)},
    )

    assert second["status"] == "completed"
    assert seen_questions == [question]
    assert saved_confirmations[0][0]["original_question"] == question
    assert saved_confirmations[0][0]["profile_candidates"] == confirmation["profile_candidates"]
    assert saved_confirmations[0][1] == user_id


def test_chat_does_not_resume_when_confirmed_profile_save_fails(monkeypatch):
    import api.chat as chat_module
    from fastapi import HTTPException
    from agent.supervisor.tools.ports import SupervisorPorts

    user_id = uuid4()
    coordinator_confirmation = {
        "type": "consultation_inputs",
        "original_question": QUESTION,
        "fields": {"monthly_net_income_krw": 2_800_000},
        "labels": {"monthly_net_income_krw": "세후 월급"},
        "profile_candidates": [{
            "field": "monthly_net_income_krw",
            "value": 2_800_000,
            "approval_supported": True,
        }],
        "consultation_only": [],
        "save_consent_required": True,
        "confirmed": False,
    }

    monkeypatch.setattr(
        chat_module,
        "prepare_consultation_confirmation",
        lambda *args, **kwargs: {
            "status": "waiting_for_user",
            "confirmation": coordinator_confirmation,
            "pending_input": [],
        },
    )
    monkeypatch.setattr(chat_module, "bind_authenticated_ports", lambda **_: SupervisorPorts())
    monkeypatch.setattr(
        chat_module,
        "save_confirmed_profile_fields",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("db unavailable")),
    )
    monkeypatch.setattr(
        chat_module,
        "prepare_turn",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("workflow must not resume after a failed save")
        ),
    )

    chat_module.sessions._sessions.clear()
    first = chat_module.chat(
        chat_module.ChatRequest(message=QUESTION, request_profile_confirmation=True),
        current_user={"user_id": str(user_id)},
    )

    with pytest.raises(HTTPException) as error:
        chat_module.chat(
            chat_module.ChatRequest(
                message="공격자가 바꾼 질문",
                consultation_id=first["consultation_id"],
                confirmation_action="confirm",
            ),
            current_user={"user_id": str(user_id)},
        )

    assert error.value.status_code == 409
