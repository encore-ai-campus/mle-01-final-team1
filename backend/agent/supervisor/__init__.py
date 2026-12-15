# Supervisor의 외부 공개 API. import만으로 자체 테스트를 실행하지 않는다.
# 상위 State 계약과 실행 책임의 경계를 유지한다.
from pathlib import Path as _Path

# Legacy import shims live outside the implementation tree.
_legacy_path = str(_Path(__file__).resolve().parent / ".compat")
if _legacy_path not in __path__:
    __path__.append(_legacy_path)

from agent.supervisor.engine.contracts import (
    Decision, MemoryRequest, ProfileRequest, ProfileResult,
    SupervisorContractError, SupervisorOutcome,
)
from agent.supervisor.engine.state import SupervisorWorkingState
from agent.supervisor.services.ports import SupervisorPorts
from agent.supervisor.services.scenarios import prepare_scenarios


def __getattr__(name: str):
    """supervisor_main.py 모듈 직접 실행 시 중복 선행 import를 피한다."""
    if name == "Supervisor":
        from agent.supervisor.supervisor_main import Supervisor
        return Supervisor
    if name in ("build_main_supervisor_node", "compile_graph"):
        from agent.supervisor.engine import graph
        return getattr(graph, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")



__all__ = [
    "Decision", "MemoryRequest", "ProfileRequest", "ProfileResult",
    "Supervisor", "SupervisorContractError", "SupervisorOutcome", "SupervisorPorts",
    "SupervisorWorkingState",
    "build_main_supervisor_node", "compile_graph", "prepare_scenarios",
]
