"""Field-bound evidence checking, independent of candidate extraction.

This module consumes a candidate; it never generates candidates or calls models.
A value needs a complete source atom, a compatible field role, exact shared
normalization and resolved context. These proofs authorize consultation only.
Unsupported meanings remain unverified rather than being guessed.
"""
import re

from agent.consultation.amounts import MONEY, complete_numeric_span
from agent.profile.information_normalizer import normalize_value, SIDO_ALIASES
from agent.profile.natural_language_facts import KOREAN_NUMBER, clause
from agent.supervisor.contracts import SupervisorContractError


CONSULTATION_VERIFIED = "independent_semantic_evidence"
CONSULTATION_ONLY_REASON = "independently_verified_for_consultation"
_NUMBER = rf"(?:[0-9]+|{KOREAN_NUMBER})"
_END = r"(?=$|[\s.,!?;]|입니다|이에요|예요|이고|이며|이야|이라|라고|로|은|는|을|를|[이가](?=\s))"
_AGE = re.compile(rf"(?<![가-힣\d.,])(?:만\s*)?(?P<n>{_NUMBER})\s*(?:세|살){_END}")
_BARE = re.compile(rf"(?<![가-힣\d.,])(?P<n>{_NUMBER}){_END}")
_MONEY = re.compile(MONEY)
_MONTH = re.compile(r"매달|매월|한\s*달|월급|월\s*(?:지급|급여|소득|실수령|저축|저금)")
_YEAR = re.compile(r"연봉|연간|년간|한\s*해|연\s*(?:급여|소득)")
_INCOME = re.compile(r"급여|월급|봉급|소득|지급액|실수령")
_NET = re.compile(r"세후|실수령|공제[^.!?;]{0,12}(?:마친|후|제외)|세금[^.!?;]{0,12}(?:뗀|제외|후)")
_GROSS = re.compile(r"세전|공제[^.!?;]{0,12}전|세금[^.!?;]{0,12}전")
_SAVING = re.compile(r"저축|저금")
_CAPACITY = re.compile(r"가능|여력|여유")
_PLAN = re.compile(r"목표|희망|계획|납입|불입|가입|적립식\s*상품")
_UNCERTAIN = re.compile(r"대략|대충|정도|가량|내외|안팎|즈음|쯤|아마|추정|모르|미정|확답|확실하지|정확하지|대여섯|두세|서너|이상|이하|초과|미만|사이|부터|[~～]|(?<![가-힣])약\s")
_FUTURE = re.compile(r"예정|희망|계획|내년|다음\s*달|앞으로|싶(?:어|습)|했으면|할\s*거|될\s*때")
_HYPOTHETICAL = re.compile(r"가정|가상|만약|비교표|(?:이|라|한|된)다면|상담\s*예시")
_NEGATION = re.compile(r"아니|않|취소|삭제|잘못|해당하지")
_CORRECTION = re.compile(r"정정|수정|오타|취소|잘못")
_PAST = re.compile(r"예전|과거|작년|지난|당시|이전\s*(?:주소|거주|소득|직업)")
_OTHER = re.compile(r"친구|부모|동생|언니|누나|형은|형의|형님|오빠|아버지|어머니|남편|아내|배우자|동료|타인|자녀")
_EMPLOYMENT = {
    "student": re.compile(r"(?<![가-힣])(?:대학생|대학원생|학생)(?=입니다|이에요|예요|이[다고며]|이라는|이라서|이\s*아니)|재학(?=\s*중)"),
    "employed": re.compile(r"직장인(?=입니다|이에요|이[다고며]|이라는)|재직(?=\s*중)|출근하는\s*회사(?=가\s*있)|근로계약(?=[^.!?;]{0,15}맺고\s*일)"),
    "self_employed": re.compile(r"(?<![가-힣])(?:자영업자?|개인\s*사업자)(?=입니다|이에요|예요|이[다고며지]|이라는|(?:으)?로[^.!?;]{0,12}(?:일하|운영))"),
    "job_seeking": re.compile(r"취준생(?=입니다|이에요|이[다고며])|구직(?=\s*(?:활동|중|하고))|취업[^.!?;]{0,6}준비(?=\s*(?:중|를|하고))|이력서[^.!?;]{0,10}(?:내며|내고|제출|보내)|(?:직장|일자리)[^.!?;]{0,10}(?:찾|알아보)"),
    "unemployed": re.compile(r"무직(?=입니다|이에요|이[다고며])|실업\s*상태"),
}
_REGIONS = re.compile(
    r"(?<![가-힣])(?:" + "|".join(sorted(set(SIDO_ALIASES) | set(SIDO_ALIASES.values()), key=len, reverse=True)) +
    r")(?=$|[\s.,!?;]|에|으?로|입니다|이에요|예요|이야|거주)"
)
_RESIDENCE = re.compile(r"실거주|거주|살고|살아|삽니다|생활하는\s*곳|주소|거처|이사")


def _covered(start, end, quote_start, quote_end):
    """A quote must contain an entire licensed atom, not its numeric suffix."""
    return quote_start <= start and end <= quote_end


def _context_consistent(info, window):
    if any(info[k] == "unknown" for k in ("subject", "context", "assertion")):
        return False
    if re.search(r"예문|예시|샘플|번역|인용|문구|문장|(?:지원|가입)\s*(?:조건|자격|대상|연령)|공고", window):
        return False
    # Multiple people in a new sentence require richer attribution than this
    # deterministic verifier can establish. Existing rule proofs are unaffected.
    if _OTHER.search(window) and info["subject"] != "other":
        return False
    if info["subject"] == "other" and not _OTHER.search(window):
        return False
    if _HYPOTHETICAL.search(window) or _FUTURE.search(window):
        if info["context"] != "hypothetical":
            return False
    if _PAST.search(window):
        return False  # No historical profile-value contract.
    if _NEGATION.search(window) and info["assertion"] not in {"negation", "correction"}:
        return False
    if _CORRECTION.search(window) and info["assertion"] not in {"correction", "negation"}:
        return False
    if info["assertion"] == "correction" and not _CORRECTION.search(window):
        return False
    if info["assertion"] == "negation" and not _NEGATION.search(window):
        return False
    return info["assertion"] != "question"


def _numeric_atoms(field, window):
    if field == "basic_profile.age":
        matches = list(_AGE.finditer(window))
        if not matches:
            if not re.search(r"나이|연령|연세|만으로", window):
                return []
            matches = list(_BARE.finditer(window))
        return [(m.start("n"), m.end("n"), m["n"]) for m in matches]
    return [(m.start(), m.end(), m.group()) for m in _MONEY.finditer(window)]


def _money_role(field, window):
    net, gross = bool(_NET.search(window)), bool(_GROSS.search(window))
    if field == "financial_profile.monthly_net_income_krw":
        return bool(_INCOME.search(window) and _MONTH.search(window) and net and not gross and not _YEAR.search(window))
    if field == "financial_profile.annual_gross_income_krw":
        return bool(_INCOME.search(window) and _YEAR.search(window) and gross and not net and not _MONTH.search(window))
    if field == "financial_profile.reported_monthly_savings_capacity_krw":
        return bool(_SAVING.search(window) and _CAPACITY.search(window) and _MONTH.search(window) and not _PLAN.search(window))
    return False


def _values(info, text, window, window_start, start, end):
    field = info["field"]
    if field == "basic_profile.employment_status":
        if re.search(r"수업|과제|대행|대신|검토|첨삭|없", window):
            return []
        return [(value, m.start()+window_start, m.end()+window_start)
                for value, pattern in _EMPLOYMENT.items() for m in pattern.finditer(window)
                if not ("이력서" in m.group() and not re.search(r"(?:직장|일자리|취업|채용|입사)",window))]
    if field == "basic_profile.region_sido":
        if not _RESIDENCE.search(window) or re.search(r"회사|학교|고향|출생|본적|방문|여행", window):
            return []
        return [(m.group(), m.start()+window_start, m.end()+window_start) for m in _REGIONS.finditer(window)]
    if field == "basic_profile.household_size":
        if not re.search(r"가구", window) or re.search(r"정책|사업상|산정|지원금|가족\s*수|포함됐는지|가구인지", window):
            return []
        included = re.search(r"(?:저|본인|나|자신)(?:를|을|까지)?\s*포함", text)
        registered = re.search(r"등본|주민등록", window)
        if not (included or registered):
            return []
        # An explicit total owns its count; unrelated member counts do not.
        totals = list(re.finditer(rf"(?:총|합계|전체)\s*(?P<n>{_NUMBER})\s*(?:명|인)?{_END}", window))
        matches = totals or list(_BARE.finditer(window))
        if not matches:
            matches = list(re.finditer(rf"(?<![가-힣\d])(?P<n>{_NUMBER})\s*(?:명|인){_END}", window))
        return [(m["n"],m.start("n")+window_start,m.end("n")+window_start) for m in matches]
    if field != "basic_profile.age" and not _money_role(field, window):
        return []
    return [(v,a+window_start,b+window_start) for a,b,v in _numeric_atoms(field,window)]


def _financial_window(text, start, end, field):
    """Narrow only at explicit independent roles, retaining subject and assertion checks."""
    sentence = clause(text, start, end)
    left = max(text.rfind(p, 0, start) for p in '.!?\n') + 1
    if not field.endswith("_krw"):
        return sentence, left
    # A separator alone cannot rule out a correction or another possible amount.
    boundary = re.compile(r"(?:[,;]|이고|이며|하고)\s*(?=(?:매달|매월|월급|세후|세전|실수령|생활비|저축|적금|연봉|공제|비상금))")
    edges = [0, *(m.end() for m in boundary.finditer(sentence)), len(sentence)]
    for a, b in zip(edges, edges[1:]):
        if a <= start-left and end-left <= b:
            part = sentence[a:b]
            other = sentence[:a] + " " + sentence[b:]
            if (_money_role(field, part) and not _money_role(field, other)
                    and not re.search(r"또는|아니면|혹은|사이|대신|말고|부터|~", sentence)):
                return part, left+a
    return sentence, left


def verify_semantic_evidence(information, *, user_text):
    """Return a deterministic proof or an explicit refusal, never a new value."""
    quote = information["quote"]
    start = user_text.index(quote)
    end = start + len(quote)
    sentence = clause(user_text, start, end)
    window, window_start = _financial_window(user_text, start, end, information["field"])
    if not _context_consistent(information, sentence) or not _context_consistent(information, window):
        return {"status":"unverified","reason":"semantic_context_unresolved"}
    if _UNCERTAIN.search(window):
        return {"status":"ambiguous","reason":"semantic_uncertainty"}
    atoms = _values(information,user_text,window,window_start,start,end)
    # An ambiguous field role/value in the same clause cannot be resolved merely
    # by the candidate value. In particular income basis never crosses clauses.
    values = []
    for raw, a, b in atoms:
        if information["field"].endswith("_krw") and not complete_numeric_span(user_text, a, b):
            return {"status":"unverified","reason":"semantic_atom_not_exact"}
        try:
            value = normalize_value(information["field"],raw)
        except (ValueError, SupervisorContractError):
            return {"status":"unverified","reason":"semantic_atom_not_exact"}
        values.append((value,a,b))
    if len({(type(v).__name__,str(v)) for v,_,_ in values}) > 1:
        return {"status":"ambiguous","reason":"semantic_multiple_values"}
    supported = [v for v,a,b in values if _covered(a,b,start,end)]
    if not supported:
        return {"status":"unverified","reason":"semantic_field_not_supported"}
    expected = information["value"]
    if not all(type(v) is type(expected) and v == expected for v in supported):
        return {"status":"mismatch","reason":"semantic_value_mismatch"}
    return {"status":"verified","reason":CONSULTATION_VERIFIED}
