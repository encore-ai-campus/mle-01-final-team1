"""상담 질문 형식 검증과 지원 대출 상품 조회 범위 판정."""
import re

from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question


INPUT_GUARDRAIL_POLICY_VERSION = 'loan-scope-v1'

_UNSUPPORTED_LOAN_SEARCH = re.compile(
    r"""
    (?:(?:지금|현재)\s+)?
    (?:가입할\s+수\s+있는\s+)?
    (?:신용\s*대출|주택\s*담보\s*대출|주담대)
    (?:
        (?:의)?\s*(?:상품(?:\s*(?:목록|리스트|금리))?|금리)(?:을|를|은|는)?
        \s*(?:
            (?:찾아|알려|보여|(?:추천|조회|비교)\s*해)\s*(?:줘(?:요)?|주세요)
            | 추천 | 조회
        )
        |
        (?:을|를)?\s*
        (?:(?:찾아|(?:추천|조회)\s*해)\s*(?:줘(?:요)?|주세요)|추천|조회)
    )
    \s*[?!.]*
    """,
    re.VERBOSE,
)


def is_unsupported_loan_search(question: str) -> bool:
    """명확한 단일 상품 조회만 감지하고 나머지 질문은 상담 흐름에 맡긴다."""
    normalized = ' '.join(question.split())
    return _UNSUPPORTED_LOAN_SEARCH.fullmatch(normalized) is not None


def validate_input(state):
    question=latest_question(state)
    if not question.strip() or len(question)>16000 or '\x00' in question:
        raise ValueError('INVALID_USER_INPUT')
    return question
