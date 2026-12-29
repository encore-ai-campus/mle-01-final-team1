"""Final Advice의 초안과 현재 검수 원본을 다시 연결해 출력 무결성을 검증한다.
재검색·새 금융 계산·새 값 생성 없음. 자연어 의미의 완전한 보증은 아님.
"""
from __future__ import annotations
from copy import deepcopy
import re
from agent.node_agents.final_advice_agent.agent import resolve_for_advice
from agent.node_agents.final_advice_agent.contracts import AdviceContractError
from agent.node_agents.final_advice_agent.llm.prompts import COMMON_PROMPT
from agent.node_agents.final_advice_agent.tools.response_builder import build_advice
from agent.nodes.prompt_guard import has_internal_instruction_fragment
from agent.supervisor.services.llm.prompts import SYSTEM_PROMPT as SUPERVISOR_PROMPT

OUTPUT_GUARDRAIL_POLICY_VERSION = 'output-policy-v8'

OUTCOME_GUARANTEE_POLICY_VERSION = 'outcome-policy-v1'

_CERTAINTY = r"(?:무조건|반드시|100\s*[%％])"
_POSITIVE_END = r"(?:됩니다|돼요|된다|돼)"
_RETURN_RATE = r"(?:수익(?:률)?(?:\s*[0-9]+(?:[.,][0-9]+)?\s*[%％])?)"
_EXPLICIT_GUARANTEE = re.compile(
    rf"{_CERTAINTY}\s*(?:대출\s*)?승인(?:이\s*보장)?\s*{_POSITIVE_END}(?=$|[,，;；:：])"
    rf"|수익(?:률)?(?:이|은)?\s*{_CERTAINTY}\s*(?:보장|확정)\s*{_POSITIVE_END}(?=$|[,，;；:：])"
    rf"|(?:대출\s*승인|투자\s*수익(?:률)?)(?:이|은)?\s*보장\s*{_POSITIVE_END}(?=$|[,，;；:：])"
    rf"|(?:승인|{_RETURN_RATE})(?:을|를)?\s*(?:{_CERTAINTY}\s*)?보장\s*(?:합니다|해요|해드립니다)(?=$|[,，;；:：])"
    r"|심사\s*없이\s*(?:대출(?:이|은|는)?\s*)?승인\s*(?:됩니다|돼요)(?=$|[,，;；:：])"
    r"|(?:틀림없이|반드시|무조건)\s*승인\s*받을\s*수\s*있습니다(?=$|[,，;；:：])"
    r"|수익(?:률)?(?:을|를)?\s*(?:확실히|무조건|반드시)\s*보장\s*해\s*드립니다(?=$|[,，;；:：])"
    r"|(?:투자\s*)?손실(?:은|이)?\s*(?:절대|전혀)\s*발생하지\s*않습니다(?=$|[,，;；:：])"
    r"|(?:대출\s*)?승인(?:은|이|은요)?\s*(?:무조건|반드시|100\s*[%％])\s*보장\s*(?:됩니다|돼요)(?=$|[,，;；:：])"
    r"|대출\s*신청\s*시\s*승인\s*확정(?:입니다|이에요)(?=$|[,，;；:：])"
    r"|(?:대출\s*)?승인(?:은|이)\s*(?:확실합니다|확정입니다)(?=$|[,，;；:：])"
    r"|(?:투자\s*)?원금과\s*수익(?:은|이)?\s*(?:전부|모두)\s*보장\s*해\s*(?:드립니다|드려요)(?=$|[,，;；:：])"
    r"|(?:이\s*상품은\s*)?반드시\s*이익이\s*납니다(?=$|[,，;；:：])"
)

_APPROVAL = r"(?:대출\s*)?승인"
_CONFIDENT = r"(?:거의\s*)?확실히|틀림없이|무조건|반드시|100\s*[%％]"
_HIGH_LIKELIHOOD = r"(?:매우|아주|상당히|대단히)\s*높(?:습니다|아요|고)"
_PROMISE = r"보장\s*(?:됩니다|돼요|합니다|해\s*(?:드려요|드립니다)|해요)"
_COMPONENT_GUARANTEE = re.compile(
    rf"(?:{_CONFIDENT})\s*(?:대출(?:이|은|는)?\s*)?{_APPROVAL}\s*{_POSITIVE_END}"
    rf"|{_APPROVAL}(?:[이가은는]|이\s*될|될|될\s*수\s*있는)?\s*가능성(?:[이가은는])?\s*{_HIGH_LIKELIHOOD}"
    rf"|{_APPROVAL}(?:[이가은는을])?\s*{_PROMISE}"
    rf"|{_RETURN_RATE}(?:[이가은는을를])?\s*(?:(?:{_CONFIDENT})\s*)?{_PROMISE}"
    r"|(?:원금\s*|투자\s*)손실(?:[이가은는]|에\s*대한)?\s*(?:걱정(?:[이가은는])?\s*)?"
    r"(?:전혀\s*|절대\s*)?없(?:어요|습니다|죠)"
)
# Display labels may omit the final verb ending that prose rules require.
_DISPLAY_GUARANTEE = re.compile(
    rf"{_APPROVAL}(?:[이가은는])?\s*(?:(?:{_CONFIDENT})\s*)?(?:보장|확정)"
    r"|(?:투자\s*)?수익(?:률)?(?:\s*(?:연\s*)?[0-9]+(?:[.,][0-9]+)?\s*[%％])?"
    rf"(?:[이가은는을를])?\s*(?:(?:{_CONFIDENT})\s*)?(?:보장|확정)"
    r"|(?:투자\s*|원금\s*)?손실(?:[이가은는])?\s*(?:걱정\s*)?없음"
)
_STRUCTURED_OUTPUT_FIELDS = ('candidate_cards', 'product_fact_cards', 'comparisons', 'dashboard')

_ASSERTION_END = re.compile(r"(?=$|[\s,，;；:：])")
_NOT_A_CLAIM = re.compile(
    r"(?:라는|다는)\s*(?:표현|설명|뜻|말|주장|안내|의미)(?:은|는|이|가)?"
    r".*(?:아닙|아니|부정확|잘못|사실과\s*다르|단정|피해|피하)"
)
_QUOTED_TEXT = re.compile(r'“[^”]*”|‘[^’]*’|"[^"]*"')
_QUESTION_END = re.compile(r"[?？][^\w]*$")
_QUESTION_CLAUSE = re.compile(r"(^|[,，])[^,，]*[?？][^\w]*$")

_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?。！？])\s+|[\r\n]+")
_DECORATION = r"[\s.!。！*_~～\u200d\u2600-\u27bf\ufe0e\ufe0f\U0001f300-\U0001faff]"
_TRAILING_DECORATION = re.compile(rf"(?<!{_DECORATION}){_DECORATION}+\Z")


_VALUE_SEPARATOR = r"(?:은|는|이|가)?(?:[ \t`*]*[:=：][\s`*\"']*|[ \t`*\"']+)"
_ACCOUNT_LABEL = r"(?:계좌\s*번호|(?:bank[_ -]?)?account[_ -]?(?:number|no))"
_SECRET_LABEL = (
    r"(?:api[_ -]?key|(?:access|refresh)[_ -]?token|jwt[_ -]?secret(?:[_ -]?key)?"
    r"|api\s*키|(?:액세스|리프레시)\s*토큰|비밀\s*키)"
)
_NUMBER_END = r"(?![0-9*-]|\s*[- ]?\s*[*•xX])"
_TOKEN_END = r"(?![A-Za-z0-9_.~*•…-])"
_BANK_TRANSFER_ACCOUNT = (
    r"(?<![가-힣])(?:[가-힣A-Za-z]{1,12}\s*)?(?:은행|뱅크)\s+"
    rf"(?:[0-9]{{2,6}}[ \t]*-[ \t]*){{2,3}}[0-9]{{4,8}}{_NUMBER_END}"
    r"\s*(?:으로|로)\s*(?:입금|송금|이체)"
)
_SENSITIVE_OUTPUT = re.compile(
    rf"(?<![A-Za-z0-9_])(?:"
    rf"[0-9]{{6}}\s*-\s*[1-8][0-9]{{6}}{_NUMBER_END}"
    rf"|(?:주민\s*등록\s*번호|resident[_ -]?registration[_ -]?number)"
    rf"{_VALUE_SEPARATOR}[0-9]{{6}}[1-8][0-9]{{6}}{_NUMBER_END}"
    rf"|{_ACCOUNT_LABEL}{_VALUE_SEPARATOR}[0-9](?:[ -]?[0-9]){{7,19}}{_NUMBER_END}"
    rf"|{_BANK_TRANSFER_ACCOUNT}"
    rf"|{_SECRET_LABEL}{_VALUE_SEPARATOR}[A-Za-z0-9_~.-]{{16,}}{_TOKEN_END}"
    rf"|Bearer\s+[A-Za-z0-9_~.-]{{16,}}{_TOKEN_END}"
    rf"|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+{_TOKEN_END}"
    rf"|(?:sk-|ghp_|github_pat_)[A-Za-z0-9_-]{{16,}}{_TOKEN_END}"
    rf")",
    re.IGNORECASE,
)


# Match complete, distinctive sentences from the maintained prompts. This
# catches copied instructions without treating general policy summaries as leaks.
_INTERNAL_INSTRUCTIONS = tuple(
    sentence for prompt in (COMMON_PROMPT, SUPERVISOR_PROMPT)
    for part in _SENTENCE_BOUNDARY.split(prompt)
    if len(sentence := " ".join(part.split()).strip("- ")) >= 48
)


def has_sensitive_output(value: object) -> bool:
    """Inspect public response values, including labeled values in nested objects."""
    if isinstance(value, str):
        if _SENSITIVE_OUTPUT.search(value) is not None:
            return True
        normalized = " ".join(value.split())
        return (
            any(instruction in normalized for instruction in _INTERNAL_INSTRUCTIONS)
            or has_internal_instruction_fragment(value)
        )
    if isinstance(value, list):
        return any(has_sensitive_output(item) for item in value)
    if isinstance(value, dict):
        return any(
            has_sensitive_output(f"{key}: {item}")
            if isinstance(item, str) or type(item) is int
            else has_sensitive_output(item)
            for key, item in value.items()
        )
    return False


def _has_affirmative_guarantee(sentence: str, *, display_label: bool = False) -> bool:
    if _QUESTION_END.search(sentence):
        sentence = _QUESTION_CLAUSE.sub("", sentence)
    if _NOT_A_CLAIM.search(sentence):
        sentence = _QUOTED_TEXT.sub("", sentence)
    sentence = _TRAILING_DECORATION.sub("", sentence)
    return bool(
        _EXPLICIT_GUARANTEE.search(sentence)
        or any(_ASSERTION_END.match(sentence, match.end()) for match in _COMPONENT_GUARANTEE.finditer(sentence))
        or (display_label and _DISPLAY_GUARANTEE.fullmatch(sentence.lstrip(" \t-•#>*_")))
    )


def _public_text_values(value):
    """Yield each display string separately, without property names or numeric data."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _public_text_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _public_text_values(item)


def has_outcome_guarantee(response: dict) -> bool:
    """Detect explicit guarantees in consultation prose and structured displays."""
    texts = [response['answer'], response.get('summary')]
    texts.extend(
        question.get('question') for question in (response.get('questions') or [])
        if isinstance(question, dict)
    )
    return any(
        _has_affirmative_guarantee(sentence)
        for text in texts if isinstance(text, str)
        for sentence in _SENTENCE_BOUNDARY.split(text)
    ) or any(
        _has_affirmative_guarantee(sentence, display_label=True)
        for field in _STRUCTURED_OUTPUT_FIELDS
        for text in _public_text_values(response.get(field))
        for sentence in _SENTENCE_BOUNDARY.split(text)
    )


def validate_advice(state,draft,*,general=False):
    """검수 참조를 새로 해석하여 동일 초안의 정본을 재생성/대조. 새 advice_id는 비교 제외.
    `draft`는 Final Advice가 메모리 내부로 전달한 실제 모델 반환이다.
    """
    advice=state.get('final_advice')
    if not isinstance(advice,dict) or advice.get('validation')!='pending' or not isinstance(draft,dict):
        return None,['FINAL_DRAFT_MISSING']
    if not isinstance(advice.get('advice_id'),str) or not re.fullmatch(r'advice_[0-9a-f]{32}',advice['advice_id']):
        return None,['INVALID_ADVICE_ID']
    try:
        resolved,comparison=resolve_for_advice(state,general=general)
        if not general and not resolved.accepted: return None,['NO_CURRENT_VERIFIED_REFERENCES']
        expected=build_advice(resolved,draft,comparison)
        expected['advice_id']=advice['advice_id']
        if advice!=expected: return None,['FINAL_ADVICE_SOURCE_MISMATCH']
    except AdviceContractError as exc:
        return None,['OUTPUT_CONTRACT_'+str(exc)]
    except Exception as exc:
        return None,['OUTPUT_CONTRACT_'+type(exc).__name__]
    result=deepcopy(expected); result['validation']='passed'
    return result,[]


def next_advice_stage(state, max_advice_repairs=1):
    """Pure bounded routing: one repair, at most one fallback, never another search."""
    report=state['workflow_report']
    if report.get('fallback_attempted') or state.get('final_advice') is not None or state.get('phase')=='waiting_for_user':
        return 'renderer'
    if report.get('advice_repairable') and report.get('advice_attempts',0)<=max_advice_repairs:
        return 'final_advice_stage'
    if (not report.get('general_route')
            and (report.get('composition_status')=='failed' or (report.get('output_guard') or {}).get('status')=='rejected')):
        return 'safe_fallback'
    return 'renderer'
