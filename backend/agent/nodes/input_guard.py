"""상담 질문 형식 검증과 지원 대출 상품 조회 범위 판정."""
import re

from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question


INPUT_GUARDRAIL_POLICY_VERSION = 'loan-scope-v3'

_UNSUPPORTED_LOAN_SEARCH = re.compile(
    r"""
    (?:(?:안녕하세요[,!.]?\s*|저에게\s+|제게\s+|좀\s+|지금\s+|현재\s+|은행별\s+|금리가\s+낮은\s+))*
    (?:(?:가입할|신청할)\s+수\s+있는\s+)?
    (?:신용\s*대출|주택\s*담보\s*대출|주담대)
    (?:
        (?:의)?\s*(?:상품(?:\s*(?:목록|리스트|금리))?|금리)(?:을|를|은|는|가|이|에는)?
        \s*(?:좀\s+)?(?:
            (?:찾아|알려|보여|(?:추천|조회|비교|검색)\s*해)\s*(?:줘(?:요)?|주세요|줄래(?:요)?)
            | 추천 | 조회 | 비교 | 어디가\s+(?:낮아(?:요)?|저렴해(?:요)?)
            | (?:어떤\s*게|뭐가)\s*(?:있어(?:요)?|있나요)
        )
        |
        (?:을|를)?\s*
        (?:(?:찾아|(?:추천|조회)\s*해)\s*(?:줘(?:요)?|주세요|줄래(?:요)?)|추천|조회)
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
