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


def test_selected_net_salary_becomes_save_candidate_but_gross_stays_consultation_only():
    from api.consultation_intake import selected_income_confirmation

    original = input_confirmation.build_input_confirmation(
        "직장인이고 월급 300만원인데 적금 추천해줘", "turn_1"
    )
    net = selected_income_confirmation(original, "net")
    assert {item["field"]: item["value"] for item in net["profile_candidates"]} == {
        "employment_status": "직장인", "monthly_net_income_krw": 3_000_000,
    }
    assert all(item["field"] != "reported_monthly_income_krw" for item in net["consultation_only"])
    gross = selected_income_confirmation(original, "gross")
    assert {item["field"] for item in gross["profile_candidates"]} == {"employment_status"}
    assert any(item["field"] == "reported_monthly_income_krw" for item in gross["consultation_only"])


@pytest.mark.parametrize("basis,expected_fields", [
    ("net", {"employment_status", "monthly_net_income_krw"}),
    ("gross", {"employment_status"}),
])
def test_confirmed_ambiguous_income_saves_only_selected_fields(monkeypatch, basis, expected_fields):
    import api.chat as chat_module

    confirmation = input_confirmation.build_input_confirmation(
        "직장인이고 월급 300만원인데 적금 추천해줘", "turn_1"
    )
    monkeypatch.setattr(chat_module, "prepare_consultation_confirmation", lambda *args, **kwargs: {
        "confirmation": confirmation, "pending_input": [],
    })
    monkeypatch.setattr(chat_module, "bind_authenticated_ports", lambda **kwargs: None)
    saved = []
    questions = []
    monkeypatch.setattr(chat_module, "save_confirmed_profile_fields", lambda candidate, **kwargs:
                        saved.append(candidate) or {"status": "approved", "fields": [
                            row["field"] for row in candidate["profile_candidates"]]})
    monkeypatch.setattr(chat_module, "prepare_turn", lambda session, question, **kwargs:
                        questions.append(question) or ({"pending_input": []}, {}))
    monkeypatch.setattr(chat_module, "invoke_consultation", lambda *args, **kwargs: {
        "workflow_report": {"status": "completed", "response": {"answer": "완료", "candidate_cards": [],
                                                            "comparisons": [], "dashboard": None}},
        "final_advice": {"validation": "passed", "advice_id": "advice_1"},
    })
    chat_module.sessions._sessions.clear()
    owner = {"user_id": str(uuid4())}
    first = chat_module.chat(chat_module.ChatRequest(
        message="직장인이고 월급 300만원인데 적금 추천해줘", request_profile_confirmation=True,
    ), current_user=owner)
    chat_module.chat(chat_module.ChatRequest(
        message="확인", consultation_id=first["consultation_id"], confirmation_action="confirm",
        income_basis=basis,
    ), current_user=owner)
    assert {row["field"] for row in saved[0]["profile_candidates"]} == expected_fields
    assert ("세후" if basis == "net" else "세전") in questions[0]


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
        ("run.started", None),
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

    real_prepare_turn = chat_module.prepare_turn

    def prepare_turn(session, question, **kwargs):
        seen_questions.append(question)
        return real_prepare_turn(session, question, **kwargs)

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


def test_followup_profile_save_is_optional_and_persists_on_approval(monkeypatch):
    import api.chat as chat_module
    from api import profile_save
    from agent.supervisor.tools.ports import SupervisorPorts

    user_id = uuid4()
    user = {"user_id": str(user_id)}
    saved = []
    monkeypatch.setattr(chat_module, "bind_authenticated_ports", lambda **_: SupervisorPorts(
        get_profile_fields=lambda paths: {"financial_profile": {"monthly_net_income_krw": 2_500_000}},
    ))
    monkeypatch.setattr(chat_module, "invoke_consultation", lambda state, **_: {
        "workflow_report": {"status": "completed", "response": {"answer": "상담 답변"}},
        "final_advice": {"validation": "passed", "advice_id": "advice_1"},
    })
    monkeypatch.setattr(chat_module, "finish_turn", lambda *args, **kwargs: None)
    monkeypatch.setattr(profile_save, "save_confirmed_profile_fields", lambda data, **kwargs:
        saved.append((data["profile_candidates"], kwargs["authenticated_user_id"])) or {"status": "approved"})

    first = chat_module.chat(chat_module.ChatRequest(message="적금 추천해줘"), current_user=user)
    sid = first["consultation_id"]
    request = chat_module.ChatRequest(message="세후 월급은 300만 원이에요", consultation_id=sid)
    followup = chat_module.chat(request, current_user=user)
    assert followup["response"]["answer"] == "상담 답변"
    proposal = followup["response"]["profile_save"]
    assert proposal["fields"] == [{
        "field": "monthly_net_income_krw", "label": "세후 월급",
        "value": 3_000_000, "current_value": 2_500_000,
    }]
    assert not saved

    action = chat_module.ApprovalRequest(consultation_id=sid, change_id=proposal["change_id"], action="approve")
    assert chat_module.approval(action, current_user=user)["status"] == "approved"
    assert chat_module.approval(action, current_user=user)["status"] == "approved"
    assert len(saved) == 1
    assert saved[0][1] == user_id
    assert saved[0][0][0]["expected_value"] == 2_500_000


def test_followup_ambiguous_income_requires_confirmation_and_accepts_net_or_annual_gross(monkeypatch):
    from api import profile_save
    from api.consultation_sessions import ConsultationSessions
    from unittest.mock import Mock

    user_id = uuid4()
    saved = Mock(return_value={"status": "approved"})
    monkeypatch.setattr(profile_save, "save_confirmed_profile_fields", saved)
    sessions = ConsultationSessions()
    with sessions.checkout(str(user_id)) as session:
        reader = lambda paths: {"financial_profile": {
            "monthly_net_income_krw": None, "annual_gross_income_krw": None,
        }}
        proposal = profile_save.offer_profile_save(session, "월급은 300만 원이에요", {}, None, reader)
        assert proposal["reported_monthly_income_krw"] == 3_000_000
        with pytest.raises(ValueError):
            profile_save.resolve_profile_save(session, user_id, proposal["change_id"], "approve")
        saved.assert_not_called()

        profile_save.resolve_profile_save(session, user_id, proposal["change_id"], "approve", "net")
        assert saved.call_args.args[0]["profile_candidates"][0]["value"] == 3_000_000

        gross = profile_save.offer_profile_save(session, "월급은 320만 원이에요", {}, None, reader)
        profile_save.resolve_profile_save(session, user_id, gross["change_id"], "approve", "gross", 43_000_000)
        assert saved.call_args.args[0]["profile_candidates"][0]["field"] == "annual_gross_income_krw"
        assert saved.call_args.args[0]["profile_candidates"][0]["value"] == 43_000_000


def test_followup_only_offers_newly_resolved_shared_profile_answers():
    from api.profile_save import offer_profile_save
    from api.consultation_sessions import ConsultationSessions

    previous = {"pending_input": [{"id": "salary", "status": "pending"}]}
    resolved = {"pending_input": [{
        "id": "salary", "status": "resolved", "target": "supervisor",
        "answers": {"monthly_net_income_krw": 3_000_000},
    }]}
    reader = lambda paths: {"financial_profile": {"monthly_net_income_krw": None}}
    with ConsultationSessions().checkout(str(uuid4())) as session:
        proposal = offer_profile_save(session, "추가 질문에 대한 답변입니다.", resolved, previous, reader)
        assert proposal["fields"][0]["value"] == 3_000_000
        assert offer_profile_save(session, "추가 질문에 대한 답변입니다.", resolved, resolved, reader) is None
        assert offer_profile_save(session, "세후 월급 400만 원이면 집 살 수 있을까?", {}, None, reader) is None


def test_clarified_monthly_saving_capacity_is_offered_separately_from_period():
    from api.profile_save import offer_profile_save
    from api.consultation_sessions import ConsultationSessions
    from agent.consultation.context import resolve_questions

    question = "2년 동안 50만원"
    questions = [
        {"id": "amount", "status": "pending", "question": "매달 얼마까지 저축할 수 있으신가요?",
         "target": "supervisor", "scenario_id": None, "fields": ["monthly_contribution_krw"]},
        {"id": "period", "status": "pending", "question": "몇 개월 동안 저축할 계획인가요?",
         "target": "supervisor", "scenario_id": None, "fields": ["term_months"]},
    ]
    done, partial = resolve_questions(questions, {}, question, "second_turn", budget=None)
    assert not partial
    assert done == {"amount": {"monthly_contribution_krw": 500_000}, "period": {"term_months": 24}}
    resolved = [{**item, "status": "resolved", "answers": done[item["id"]]} for item in questions]
    field = "reported_monthly_savings_capacity_krw"
    with ConsultationSessions().checkout(str(uuid4())) as session:
        result = offer_profile_save(
            session, question, {"pending_input": resolved}, {"pending_input": questions},
            lambda paths: {"financial_profile": {field: None}},
        )
        assert result["fields"] == [{"field": field, "label": "월 저축 가능액", "value": 500_000, "current_value": None}]


def test_specific_saving_plan_does_not_set_monthly_capacity():
    from api.profile_save import offer_profile_save
    from api.consultation_sessions import ConsultationSessions

    plan = {"id": "amount", "status": "pending", "question": "이 상품에 매달 얼마를 납입하시겠어요?",
            "target": "supervisor", "scenario_id": None, "fields": ["monthly_contribution_krw"]}
    with ConsultationSessions().checkout(str(uuid4())) as session:
        def unexpected_read(paths):
            raise AssertionError("A specific plan must not offer a profile write")
        resolved = {**plan, "status": "resolved", "answers": {"monthly_contribution_krw": 500_000}}
        assert offer_profile_save(session, "매달 50만원씩 저축하고 싶어요",
                                  {"pending_input": [resolved]}, {"pending_input": [plan]}, unexpected_read) is None


@pytest.mark.parametrize("natural_reply", [False, True])
def test_partial_clarification_can_offer_savings_capacity_before_other_fields(monkeypatch, natural_reply):
    import api.chat as chat_module
    from api import profile_save
    from agent.supervisor.tools.ports import SupervisorPorts

    field = "reported_monthly_savings_capacity_krw"
    person = uuid4()
    user = {"user_id": str(person)}
    persisted = []
    pending = {
        "id": "ask_capacity", "status": "pending", "target": "supervisor", "scenario_id": None,
        "question": "월 저축 가능액, 희망 저축 기간, 현재 모아둔 저축액을 알려주세요.",
        "fields": ["monthly_contribution_krw", "term_months", "initial_savings_krw"],
    }
    monkeypatch.setattr(chat_module, "bind_authenticated_ports", lambda **_: SupervisorPorts(
        get_profile_fields=lambda paths: {"financial_profile": {field: None}},
    ))
    monkeypatch.setattr(chat_module, "invoke_consultation", lambda state, **_: {
        **state, "pending_input": [pending], "phase": "waiting_for_user",
        "workflow_report": {"status": "waiting_for_user", "response": {"answer": pending["question"]}},
    })
    monkeypatch.setattr(chat_module, "finish_turn", lambda *args, **kwargs: None)
    monkeypatch.setattr(profile_save, "save_confirmed_profile_fields", lambda confirmation, **kwargs:
        persisted.extend(confirmation["profile_candidates"]) or {"status": "approved"})

    first = chat_module.chat(chat_module.ChatRequest(message="적금 추천해줘"), current_user=user)
    sid = first["consultation_id"]
    structured = {"ask_capacity": {"monthly_contribution_krw": 500_000}}
    reply = chat_module.ChatRequest(
        message="매달 50만원 2년" if natural_reply else "추가 질문에 대한 답변입니다.",
        consultation_id=sid, clarification_reply=True, answers={} if natural_reply else structured,
    )
    second = chat_module.chat(reply, current_user=user)
    assert second["status"] == "waiting_for_user"
    assert "이번 상담" in second["response"]["answer"]
    proposal = second["response"]["profile_save"]
    assert proposal["fields"] == [{"field": field, "label": "월 저축 가능액", "value": 500_000, "current_value": None}]
    assert not persisted
    approval = chat_module.ApprovalRequest(consultation_id=sid, change_id=proposal["change_id"], action="approve")
    assert chat_module.approval(approval, current_user=user)["status"] == "approved"
    assert [item["value"] for item in persisted] == [500_000]

    another_answer = reply.model_copy(update={
        "message": "추가 질문에 대한 답변입니다.", "answers": {"ask_capacity": {"term_months": 24}},
    })
    assert "profile_save" not in chat_module.chat(another_answer, current_user=user)["response"]


def test_monthly_amount_first_shorthand_is_a_capacity_candidate_on_initial_question():
    result = input_confirmation.build_input_confirmation("매달 50만원 2년", "turn_1")
    assert result["fields"]["term_months"] == 24
    assert [(item["field"], item["value"]) for item in result["profile_candidates"]] == [
        ("reported_monthly_savings_capacity_krw", 500_000),
    ]


def test_product_payment_reply_does_not_offer_a_profile_change_even_with_monthly_shorthand():
    from api.profile_save import offer_profile_save
    from api.consultation_sessions import ConsultationSessions

    pending = {"id": "amount", "status": "pending", "target": "supervisor", "scenario_id": None,
               "question": "이 상품에 매달 얼마를 납입하시겠어요?", "fields": ["monthly_contribution_krw"]}
    with ConsultationSessions().checkout(str(uuid4())) as session:
        def unexpected_read(paths):
            raise AssertionError("A specific product payment must not update the profile")
        resolved = {**pending, "status": "resolved", "answers": {"monthly_contribution_krw": 500_000}}
        assert offer_profile_save(session, "매달 50만원 2년", {"pending_input": [resolved]},
                                  {"pending_input": [pending]}, unexpected_read) is None

def test_save_receipt_excludes_only_written_fields(monkeypatch):
    from api import profile_save
    from api.consultation_sessions import ConsultationSessions

    monkeypatch.setattr(profile_save, "_new_profile_values", lambda *args: (
        {"monthly_net_income_krw": 3200000, "employment_status": "employed"}, None,
    ))
    with ConsultationSessions().checkout(str(uuid4())) as session:
        seen = []

        def reader(paths):
            seen.extend(paths)
            return {"basic_profile": {"employment_status": "unemployed"}}

        result = profile_save.offer_profile_save(
            session, "상담", {}, None, reader,
            saved_fields={"financial_profile.monthly_net_income_krw"},
        )
        assert seen == ["basic_profile.employment_status"]
        assert [row["field"] for row in result["fields"]] == ["employment_status"]


def test_consult_only_choice_is_session_local():
    from api.consultation_sessions import ConsultationSessions

    store = ConsultationSessions()
    owner = str(uuid4())
    with store.checkout(owner) as session:
        session.profile_consult_only = True
        sid = session.consultation_id
    with store.checkout(owner, sid) as session:
        assert session.profile_consult_only is True
    with store.checkout(owner) as session:
        assert session.profile_consult_only is False
