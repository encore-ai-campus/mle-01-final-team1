"""개발용 Entry Router/Context Loader. 신뢰된 로컬 State 입력만 사용한다.
인증 DB 프로필과 Memory는 Supervisor factory에 서버 포트를 주입해야 한다.
"""
from __future__ import annotations
from agent.guardrails.input_guard import validate_input


def prepare_input(raw,question):
    from agent.supervisor.runtime import make_input
    state=make_input(raw,question)
    validate_input(state)
    return state


def load_context(state):
    """이미 로드된 프로필·메시지를 재조회하지 않는다. 내부 포트가 필요 항목을 조회한다."""
    validate_input(state)
    return {}
