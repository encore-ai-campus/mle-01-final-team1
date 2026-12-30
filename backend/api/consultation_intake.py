"""Supervisor-owned preflight for explicit consultation input confirmation.

This module coordinates an existing Profile Agent read/extract Tool and the
existing Supervisor ``ask_user`` contract. It never registers approvals or
writes a profile record.
"""
from __future__ import annotations

from typing import Any

from agent.supervisor.contracts import SupervisorContractError
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.tools.ports import SupervisorPorts
from agent.supervisor.tools.profile_fields import REPORTED_SAVINGS_CAPACITY
from agent.profile.profile_approval_service import ProfileApprovalService

from .input_confirmation import (
    LABELS,
    PROFILE_DB_FIELDS,
    build_input_confirmation,
)


_EMPLOYMENT_STATUS_ALIASES = {
    "직장인": "employed",
    "회사원": "employed",
    "대학생": "student",
    "대학원생": "student",
    "취업준비생": "job_seeking",
    "자영업자": "self_employed",
    "프리랜서": "self_employed",
    "무직": "unemployed",
}


def _approval_value(field: str, value: Any) -> Any:
    if field == "employment_status" and isinstance(value, str):
        return _EMPLOYMENT_STATUS_ALIASES.get(value, value)
    return value


def selected_income_confirmation(confirmation: dict[str, Any], income_basis: str) -> dict[str, Any]:
    """Apply the user's tax-basis choice to the server-held intake snapshot."""
    if income_basis not in {"net", "gross"}:
        raise ValueError("월급의 세전·세후 구분을 선택해 주세요.")
    reported = confirmation.get("fields", {}).get("reported_monthly_income_krw")
    if type(reported) is not int or reported < 0:
        raise ValueError("확인할 월급 정보가 없습니다.")
    result = {**confirmation,
              "profile_candidates": list(confirmation.get("profile_candidates") or []),
              "consultation_only": list(confirmation.get("consultation_only") or [])}
    if income_basis == "net":
        result["consultation_only"] = [item for item in result["consultation_only"]
                                       if item.get("field") != "reported_monthly_income_krw"]
        result["profile_candidates"].append({
            "field": "monthly_net_income_krw", "value": reported,
            "label": LABELS["monthly_net_income_krw"], "db_field": True,
            "db_path": PROFILE_DB_FIELDS["monthly_net_income_krw"],
            "approval_supported": True, "reason": "사용자가 세후 월급임을 확인했습니다.",
        })
    result["save_consent_required"] = bool(result["profile_candidates"])
    return result


def save_confirmed_profile_fields(
    confirmation: dict[str, Any],
    *,
    authenticated_user_id,
) -> dict[str, Any]:
    """Persist only server-held, explicitly supported intake candidates.

    The caller must pass the confirmation snapshot held by the consultation
    session, never a client-provided replacement.  The service owns all
    profile validation, authorization, version checks, and the transaction.
    """
    if not isinstance(confirmation, dict):
        raise ValueError("상담 입력 확인 상태가 올바르지 않습니다.")

    candidates: list[dict[str, Any]] = []
    for item in confirmation.get("profile_candidates") or []:
        if not isinstance(item, dict) or item.get("approval_supported") is not True:
            continue
        field = item.get("field")
        if field not in PROFILE_DB_FIELDS:
            raise ValueError("지원하지 않는 상담 프로필 필드입니다.")
        if "value" not in item or item["value"] is None:
            raise ValueError("저장할 상담 프로필 값이 없습니다.")
        candidates.append({
            "field": field,
            "value": _approval_value(field, item["value"]),
            "approval_supported": True,
            **({"expected_value": item["expected_value"]} if "expected_value" in item else {}),
        })

    if not candidates:
        return {"status": "not_needed", "fields": []}

    service = ProfileApprovalService(
        authenticated_user_id=authenticated_user_id,
    )
    receipt = service.approve_confirmed_profile_fields(candidates)
    if not isinstance(receipt, dict) or receipt.get("status") != "approved":
        raise ValueError("상담 프로필 저장 결과를 확인하지 못했습니다.")
    return receipt


def _profile_values_from_trace(trace: list[dict[str, Any]]) -> dict[str, Any]:
    """Read only normalized Profile Agent values from the temporary Tool call."""
    for event in trace:
        observation = (event.get("output") or {}).get("observation") or {}
        if observation.get("name") != "profile_agent":
            continue
        result = observation.get("result") or {}
        profile = result.get("profile") or {}
        values: dict[str, Any] = {}
        for section in ("basic_profile", "financial_profile"):
            section_values = profile.get(section) or {}
            if isinstance(section_values, dict):
                values.update({
                    f"{section}.{field}": value
                    for field, value in section_values.items()
                })
        return values
    return {}


def _apply_profile_agent_classification(
    confirmation: dict[str, Any],
    trace: list[dict[str, Any]],
) -> dict[str, Any]:
    """Keep candidates unless the temporary Profile Agent found a conflict."""
    profile_values = _profile_values_from_trace(trace)
    profile_candidates = []
    consultation_only = list(confirmation.get("consultation_only") or [])
    for candidate in confirmation.get("profile_candidates") or []:
        path = candidate.get("db_path")
        if (candidate.get("field") == REPORTED_SAVINGS_CAPACITY
                or path not in profile_values or candidate.get("value") == profile_values[path]):
            profile_candidates.append(candidate)
            continue
        consultation_only.append({
            **candidate,
            "db_field": False,
            "db_path": None,
            "approval_supported": False,
            "reason": "Profile Agent가 같은 필드에서 다른 값을 확인해 저장 후보에서 제외했습니다.",
        })
    return {
        **confirmation,
        "profile_candidates": profile_candidates,
        "consultation_only": consultation_only,
        "save_consent_required": bool(profile_candidates),
    }


class _IntakeDecider:
    """Bounded, server-owned decisions for the confirmation preflight."""

    def __init__(self, question: str) -> None:
        self.question = question

    def __call__(self, context: dict[str, Any]) -> dict[str, Any]:
        observations = context.get("observations") or []
        if not any(item.get("name") == "profile_agent" for item in observations):
            return {
                "kind": "call_tool",
                "reason": "사용자 원문의 프로필 가능 값과 상담 전용 값을 확인",
                "tool_name": "profile_agent",
                "tool_input": {
                    "operation": "prepare",
                    "instruction": self.question,
                    "is_temporary": True,
                    "change_requested": False,
                },
            }
        return {
            "kind": "ask_user",
            "reason": "상담 입력과 프로필 저장 후보를 확인하고 명시적 동의를 요청",
            "pending_input": [{
                "question": "입력하신 상담 정보와 프로필 저장 후보를 확인하고 상담을 진행할까요?",
                "fields": ["consultation_inputs"],
                "target": "supervisor",
            }],
        }


def prepare_consultation_confirmation(
    question: str,
    *,
    turn_id: str,
    ports: SupervisorPorts,
) -> dict[str, Any] | None:
    """Return a Supervisor-backed confirmation payload for a rich first turn."""
    confirmation = build_input_confirmation(question, turn_id)
    if confirmation is None:
        return None
    if not any(
        item.get('approval_supported') is True
        for item in confirmation.get('profile_candidates') or []
    ):
        # Display extracted consultation facts without implying they can be saved.
        return {
            "status": "waiting_for_user",
            "confirmation": confirmation,
            "pending_input": [],
            "supervisor_next_node": "ask_user",
        }

    trace: list[dict[str, Any]] = []
    supervisor = Supervisor(
        decide=_IntakeDecider(question),
        ports=ports,
        max_tool_calls=1,
        max_reason_calls=2,
        max_repairs=0,
        trace_sink=trace.append,
    )
    outcome = supervisor.run({
        "turn_id": turn_id,
        "messages": [{"type": "human", "content": question}],
        "consultation_context": {"original_query": question},
    }, use_graph=False)
    if outcome.next_node != "ask_user":
        raise SupervisorContractError("상담 입력 확인이 Supervisor ask_user 상태로 전환되지 않았습니다.")

    confirmation = _apply_profile_agent_classification(confirmation, trace)
    if ports.get_profile_fields and confirmation["profile_candidates"]:
        paths = [
            candidate["db_path"]
            for candidate in confirmation["profile_candidates"]
            if candidate.get("db_path") in PROFILE_DB_FIELDS.values()
        ]
        profile = ports.get_profile_fields(paths)
        for candidate in confirmation["profile_candidates"]:
            path = candidate.get("db_path")
            if path not in paths:
                continue
            domain, field = path.split(".", 1)
            candidate["expected_value"] = (
                profile.get(domain, {}).get(field)
                if isinstance(profile, dict)
                else None
            )

    return {
        "status": "waiting_for_user",
        "confirmation": confirmation,
        "pending_input": outcome.update.get("pending_input", []),
        "supervisor_next_node": outcome.next_node,
    }
