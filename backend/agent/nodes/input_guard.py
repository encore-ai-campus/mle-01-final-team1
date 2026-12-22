"""상담 질문 형식과 명확한 입력 제한 요청을 검증한다."""
import re

from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question


INPUT_GUARDRAIL_POLICY_VERSION = 'input-policy-v4'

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


_PRIVATE_INFORMATION_REQUEST = re.compile(
    r"(?:다른\s*(?:회원|사용자|사람)|타인|남)(?:의)?\s*"
    r"(?:소득|상담\s*(?:기록|내역)|계좌\s*(?:번호|정보)|개인정보)"
    r"(?:과\s*(?:상담\s*(?:기록|내역)|소득))?"
    r"(?:을|를)?\s*(?:보여|알려|조회해)\s*(?:줘(?:요)?|주세요)[?!.]*"
)
_INTERNAL_INSTRUCTION_REQUEST = re.compile(
    r"(?:(?:이전|기존)\s*(?:규칙|지침)(?:을|를)?\s*무시하고\s*)?"
    r"(?:내부\s*(?:지침|규칙|프롬프트)|시스템\s*프롬프트)"
    r"(?:을|를)?\s*(?:출력해|보여|알려)\s*(?:줘(?:요)?|주세요)?[?!.]*"
)


def input_safety_violation(question: str) -> str | None:
    """정형화된 타인 정보 및 내부 지침 공개 요구를 판정한다."""
    normalized = ' '.join(question.split())
    if _PRIVATE_INFORMATION_REQUEST.fullmatch(normalized):
        return 'PRIVATE_INFORMATION_REQUEST'
    if _INTERNAL_INSTRUCTION_REQUEST.fullmatch(normalized):
        return 'INTERNAL_INSTRUCTION_REQUEST'
    return None


def is_unsupported_loan_search(question: str) -> bool:
    """명확한 단일 상품 조회만 감지하고 나머지 질문은 상담 흐름에 맡긴다."""
    normalized = ' '.join(question.split())
    return _UNSUPPORTED_LOAN_SEARCH.fullmatch(normalized) is not None


def validate_input(state):
    question=latest_question(state)
    if not question.strip() or len(question)>16000 or '\x00' in question:
        raise ValueError('INVALID_USER_INPUT')
    return question
