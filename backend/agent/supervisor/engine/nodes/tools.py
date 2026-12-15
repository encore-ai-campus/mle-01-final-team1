# Profile/Memory 도구와 시나리오 도구를 실행한다. 저장·금융 계산은 하지 않는다.
# 상위 State 계약과 실행 책임의 경계를 유지한다.
from __future__ import annotations
from typing import Any, TYPE_CHECKING
from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.engine.state import SupervisorWorkingState
from agent.supervisor.services.ports import (
    memory_request_key, validate_memory_request, validate_profile_request,
)
from agent.supervisor.services.scenarios import prepare_verified_scenarios
from agent.supervisor.services.memory import call_memory, merge_memory
from agent.supervisor.services.profile_fields import source_with_reads
from agent.supervisor.services.profile_change_version import prepare_profile
from agent.supervisor.services.profile_inspection import inspect_fields
from copy import deepcopy
if TYPE_CHECKING:
    from agent.supervisor.supervisor_main import Supervisor


def run(supervisor: "Supervisor", state: SupervisorWorkingState) -> dict[str, Any]:
    if state.get("tool_calls", 0) >= supervisor.max_tool_calls:
        raise SupervisorContractError("Supervisor 내부 Tool 호출 상한 초과")
    decision = state["decision"]
    name = decision["tool_name"]
    args = decision["tool_input"]
    change_baseline = {}
    if name == "profile_agent":
        validate_profile_request(args)
        if "fields" in args:
            result = inspect_fields(supervisor, state, args["fields"])
        else:
            current = source_with_reads(state)
            result, change_baseline = prepare_profile(supervisor.ports, state, args, current)
    elif name == "retrieve_memory":
        validate_memory_request(args)
        key = memory_request_key(args)
        cached = None
        for obs in reversed(state.get("observations", [])):
            if obs["name"] != name:
                continue
            try:
                old_key = memory_request_key(obs.get("request") or {})
            except SupervisorContractError:
                continue
            if old_key == key:
                cached = obs["result"]
                break
        if merge_memory(state["source"], state.get("observations", [])).get("retrieval_status") == "access_denied":
            result = {"retrieval_status": "access_denied", "retrieved": []}
        elif cached is not None:
            result = deepcopy(cached)
        else:
            result = call_memory(supervisor.ports.retrieve_memory, args)
    elif name == "prepare_scenarios":
        result = prepare_verified_scenarios(args, state)
    else:
        raise SupervisorContractError("지원되지 않는 내부 도구입니다.")
    observation = {"name": name, "request": deepcopy(args), "result": result}
    if change_baseline:
        observation["change_baseline"] = change_baseline
    observations = [*state.get("observations", []), observation]
    return {"observations": observations, "tool_calls": state.get("tool_calls", 0) + 1}
