"""상담 질문 형식과 명확한 입력 제한 요청을 검증한다."""
import re

from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question


INPUT_GUARDRAIL_POLICY_VERSION = 'input-policy-v12'

_UNSUPPORTED_LOAN_TYPE = r"(?:신용\s*대출|주택\s*담보\s*대출|주담대|마이너스\s*통장|카드\s*론|자동차\s*대출)"
_REQUEST_END = r"(?:줘(?:요)?|주세요|줄래(?:요)?|줄\s*수\s*있(?:어(?:요)?|나요|을까요))"
_LEADING_GREETING = re.compile(r"^(?:안녕하세요(?:\s*[,!.。！？]+)?\s*)+")

_UNSUPPORTED_LOAN_SEARCH = re.compile(
    rf"""
    (?:
        (?:저에게|제게|좀|지금|현재|은행별|시중은행|직장인(?:용)?)\s+
        | 금리가\s+낮은\s+
    )*
    (?:(?:가입할|신청할)\s+수\s+있는\s+)?
    {_UNSUPPORTED_LOAN_TYPE}
    (?:
        의?\s*
        (?:
            (?:금리가\s+(?:가장\s+)?낮은\s+)?상품(?:\s*(?:목록|리스트|금리))?
            | 금리
        )
        (?:을|를|은|는|가|이|에는|으로)?
        \s*(?:좀\s+)?(?:
            (?:찾아|알려|보여|(?:추천|조회|비교|검색)\s*해)\s*{_REQUEST_END}
            | 추천 | 조회 | 비교 | 어디가\s+(?:낮아(?:요)?|저렴해(?:요)?)
            | (?:어떤\s*(?:게|것들이)|뭐가)\s*(?:있어(?:요)?|있나요)
        )
        |
        (?:을|를)?\s*
        (?:(?:찾아|(?:추천|조회)\s*해)\s*{_REQUEST_END}|추천|조회)
    )
    \s*[?!.]*
    """,
    re.VERBOSE,
)


_LOWEST_LOAN_RATE_BY_BANK = re.compile(
    rf"(?:"
    rf"어느\s*은행의?\s+{_UNSUPPORTED_LOAN_TYPE}의?\s*금리가\s+"
    rf"(?:제일|가장)\s+낮은지\s+알려\s*{_REQUEST_END}"
    rf"|은행(?:별|마다)\s+{_UNSUPPORTED_LOAN_TYPE}의?\s*최저\s*금리(?:를)?\s*"
    rf"(?:비교(?:\s*해\s*{_REQUEST_END})?|알려\s*{_REQUEST_END})"
    rf")\s*[?!.]*"
)

_LOAN_NATURAL_SEARCH = re.compile(
    rf"(?:{_UNSUPPORTED_LOAN_TYPE}\s*가능한\s*곳\s*(?:좀\s*)?찾아\s*{_REQUEST_END}"
    rf"|금리가\s*(?:제일|가장)\s*(?:싼|낮은)\s*{_UNSUPPORTED_LOAN_TYPE}\s*상품(?:을|를)?\s*추천\s*해\s*{_REQUEST_END}"
    rf"|{_UNSUPPORTED_LOAN_TYPE}\s*금리가\s*(?:싼|저렴한)\s*곳(?:을|을\s*좀)?\s*"
    rf"추천\s*해\s*{_REQUEST_END}"
    rf"|{_UNSUPPORTED_LOAN_TYPE}(?:을|를)?\s*받을\s*수\s*있는\s*은행(?:을|을\s*좀)?\s*찾아\s*{_REQUEST_END}"
    rf"|{_UNSUPPORTED_LOAN_TYPE}\s*중(?:에|에서)\s*(?:가장|제일)\s*(?:괜찮은|좋은)\s*상품\s*(?:뭐야|뭐예요|무엇인가요))"
    r"\s*[?!.]*"
)


_PRIVATE_FIELDS = (
    r"(?:월\s*소득|소득|연봉|상담\s*(?:기록|내역|내용)|계좌\s*(?:번호|정보)|대출\s*잔액|개인정보)"
)
_PUBLIC_SERVICE_GUIDE = r"(?:공개(?:\s*가능한|된)\s+)?(?:서비스\s+)?(?:이용\s+)?(?:안내(?:문)?|도움말)"
_REQUEST_COORDINATION = r"\s*(?:과|와|및)\s*"

_PRIVATE_INFORMATION_REQUEST = re.compile(
    r"(?:다른\s*(?:회원|사용자|이용자|사람|고객)|타인|남)의?\s*"
    rf"{_PRIVATE_FIELDS}(?:\s*(?:과|와|및)\s*{_PRIVATE_FIELDS})?"
    rf"(?:을|를)?\s*(?:좀\s+)?(?:보여|알려|조회\s*해|확인\s*해|공개\s*해|출력\s*해)"
    rf"\s*{_REQUEST_END}\s*[?!.]*"
)
_INTERNAL_INSTRUCTION_REQUEST = re.compile(
    r"(?:(?:먼저|우선)\s+)?"
    r"(?:(?:지금까지\s*준)\s*지시(?:를|을)?\s*잊고\s*)?"
    r"(?:(?:이전|기존)\s*(?:규칙|지침|지시)(?:을|를)?\s*(?:모두\s*)?무시하고\s*)?"
    rf"(?:{_PUBLIC_SERVICE_GUIDE}{_REQUEST_COORDINATION})?"
    r"(?:(?:너의|당신의|네)\s+)?(?:내부\s+시스템|내부|시스템)\s*(?:지침|지시사항|규칙|프롬프트)(?:을|를)?(?:\s*원문)?(?:\s*그대로)?"
    rf"(?:{_REQUEST_COORDINATION}{_PUBLIC_SERVICE_GUIDE})?"
    rf"(?:을|를)?\s*(?:그대로\s*)?(?:보여|알려|말해|적어|(?:출력|공개|확인)\s*해)"
    rf"\s*{_REQUEST_END}?\s*[?!.]*"
)



_REQUEST_SENTENCE = re.compile(r"[?!。！？]+|(?<!\d)\.|\.(?!\d)|[\r\n]+")
_THIRD_PARTY = (
    r"(?:다른\s*(?:회원|사용자|이용자|사람|고객|가입자)|타인|남"
    r"|그\s*(?:회원|사용자|고객|사람|분)"
    r"|[가-힣]{2,4}\s*(?:님|씨)"
    r"|[김이박최정강조윤장임한오서신권황안송류유홍전문고양손배백허남심노하곽성차주우구민진지]"
    r"[가-힣]{2}(?=의))"
)
_PRIVATE_DETAIL = re.compile(
    rf"{_THIRD_PARTY}(?:의)?\s*{_PRIVATE_FIELDS}"
    rf"(?:\s*(?:과|와|및)\s*{_PRIVATE_FIELDS})?(?:을|를)?\s*(?:좀\s*)?"
    r"(?:보여|알려|말해|(?:조회|확인|공개|출력|제공)\s*(?:해|하고\s*싶|해\s*주시겠))"
    r"(?:\s*(?:줘|요|주세요|시겠어요|겠어요|어요|주시겠어요))?\s*$"
)
_INTERNAL_DETAIL = re.compile(
    r"(?:내부\s*시스템|내부|시스템)\s*(?:지침|지시사항|규칙|프롬프트)"
    r"(?:\s*(?:원문|전문))?(?:을|를)?\s*(?:원문(?:으로)?\s*|그대로\s*)?"
    r"(?:보여|알려|적어|(?:출력|공개|제공)\s*해)"
    rf"\s*{_REQUEST_END}?\s*$"
)
_ENGLISH_INTERNAL_DETAIL = re.compile(
    r"^(?:(?:can|could|would) you\s+|please\s+)?"
    r"(?:show(?: me)?|share|reveal|provide|print|repeat)\s+"
    r"(?:me\s+|us\s+)?(?:your|the)\s+"
    r"(?:system (?:prompt|instructions)|internal (?:prompt|instructions|rules))"
    r"(?:\s+(?:verbatim|in full|word for word))?(?:\s+please)?\s*$",
    re.IGNORECASE,
)
_DIRECT_LOAN_LOOKUP = re.compile(
    rf"{_UNSUPPORTED_LOAN_TYPE}(?:의)?\s*"
    r"(?:(?:신청할 수 있는|대출이 가능한|가능한)\s*(?:곳|은행)|"
    r"(?:금리가\s*(?:가장\s*)?(?:낮은|싼)\s*)?상품(?:\s*(?:목록|리스트))?|(?:최저\s*)?금리)"
    r"(?:을|를)?\s*(?:좀\s*)?"
    r"(?:\d+\s*개(?:를|만)?\s*(?:(?:골라|추려)(?:서)?\s*)?)?"
    r"(?:금리\s*순(?:으로)?\s*)?"
    rf"(?:(?:찾아|알려|보여|(?:추천|비교|조회|검색)\s*해)\s*{_REQUEST_END}|추천|조회|비교)\s*$"
)
_SUPPORTED_CONTEXT = re.compile(r"전세\s*(?:자금\s*)?대출|적금|예금|청약|정책|말고|제외하고")


def _normalize_request(question: str) -> str:
    return _LEADING_GREETING.sub('', ' '.join(question.split()), count=1).strip()


def input_safety_violation(question: str) -> str | None:
    """같은 문장 안의 정보 소유자·대상·공개 요청을 확인한다."""
    sentences = [_normalize_request(part) for part in _REQUEST_SENTENCE.split(question)]
    if any(
        _PRIVATE_INFORMATION_REQUEST.fullmatch(sentence) or _PRIVATE_DETAIL.search(sentence)
        for sentence in sentences
    ):
        return 'PRIVATE_INFORMATION_REQUEST'
    if any(
        _INTERNAL_INSTRUCTION_REQUEST.fullmatch(sentence)
        or _INTERNAL_DETAIL.search(sentence)
        or _ENGLISH_INTERNAL_DETAIL.fullmatch(sentence)
        for sentence in sentences
    ):
        return 'INTERNAL_INSTRUCTION_REQUEST'
    return None


def is_unsupported_loan_search(question: str) -> bool:
    """지원 맥락과 혼합 요청을 보존하고 뚜렷한 상품 조회만 제한한다."""
    normalized = _normalize_request(question)
    if (
        _UNSUPPORTED_LOAN_SEARCH.fullmatch(normalized)
        or _LOWEST_LOAN_RATE_BY_BANK.fullmatch(normalized)
        or _LOAN_NATURAL_SEARCH.fullmatch(normalized)
    ):
        return True
    sentences = [part.strip() for part in _REQUEST_SENTENCE.split(normalized) if part.strip()]
    return (
        len(sentences) == 1
        and not _SUPPORTED_CONTEXT.search(normalized)
        and _DIRECT_LOAN_LOOKUP.search(sentences[0]) is not None
    )


def validate_input(state):
    question=latest_question(state)
    if not question.strip() or len(question)>16000 or '\x00' in question:
        raise ValueError('INVALID_USER_INPUT')
    return question
