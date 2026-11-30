"""Final Advice 전용 계약. 전문 작업 Envelope와 공용 MainState를 변경하지 않는다."""
from __future__ import annotations
from typing import Any, Literal, TypedDict


class AdviceResult(TypedDict):
    status: Literal['draft_ready', 'partial', 'needs_input', 'blocked', 'failed']
    final_advice: dict[str, Any] | None
    diagnostics: dict[str, Any]


class AdviceContractError(ValueError):
    """입력/모델 반환이 계약을 위반했다. 민감한 원문은 예외에 포함하지 않는다."""
    def __init__(self, code: str, *, details: dict | None = None):
        super().__init__(code)
        self.details = details or {}


class AdviceBlocked(AdviceContractError):
    def __init__(self, code: str, *, needs_input: bool = False):
        super().__init__(code)
        self.code = code
        self.needs_input = needs_input
