"""Semantic selection and native adapters. The standalone prototype is lazy."""
from agent.supervisor.engine.semantic_contracts import (
    CompilerPort, ContractError, DecisionPort, Outcome, ProfilePort,
    Requirement, Route, Selection, Template, Turn,
)
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent.supervisor.testing.standalone.orchestrator import Supervisor


def __getattr__(name: str):
    if name == "Supervisor":
        from agent.supervisor.testing.standalone.orchestrator import Supervisor
        return Supervisor
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "Supervisor", "Turn", "Template", "Requirement", "Route", "Selection",
    "Outcome", "ContractError", "DecisionPort", "ProfilePort", "CompilerPort",
]
