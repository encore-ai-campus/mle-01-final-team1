"""Single parser for explicit Korean won amounts and periods.

Every intake path (Supervisor template intake, consultation context, consultation
scope, search amount limits, Fund argument checks) must read the same quote as the
same value; otherwise a value handed from one node to the next no longer matches
its quote and is rejected downstream. Only unambiguous forms are accepted:
`N원`, `N(억|천만|백만|십만|만|천|백|십)원` and the compound `N억 M(unit)원`.
Anything else (e.g. `3천5백만원`, malformed comma groups) is None, never a guess.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

MONEY_MAX = 10**15
MAX_MONTHS = 600
UNITS = {'': 1, '억': 10**8, '천만': 10**7, '백만': 10**6, '십만': 10**5, '만': 10**4, '천': 1000, '백': 100, '십': 10}
_UNIT = r'(?:억|천만|백만|십만|만|천|백|십)'
_SUB_UNIT = r'(?:천만|백만|십만|만|천|백|십)'
_NUMBER = r'\d[\d,]*(?:\.\d+)?'
# Simple amount; the lookbehind keeps `1.5만원`/`1,000원` from matching a suffix.
AMOUNT = rf'(?<![\d.,]){_NUMBER}(?:\s*{_UNIT})?\s*원'
# Compound first, so `1억 5천만 원` is never read as its `5천만 원` suffix.
MONEY = rf'(?<![\d.,])(?:{_NUMBER}\s*억\s*{_NUMBER}\s*{_SUB_UNIT}\s*원|{_NUMBER}(?:\s*{_UNIT})?\s*원)'
# Compound first here too: `1년 6개월` is 18 months, never its `6개월` suffix.
DURATION = r'(?<![\d.])(?:\d{1,2}\s*년\s*(?:\d{1,2}\s*(?:개월|달)|반(?![가-힣])|반(?=\s*(?:동안|짜리|만기|간|으로|이면|이|은|을)))|(?<!\d년)(?<!\d년\s)\d{1,3}\s*(?:개월|년|달))'

# Shared labelled amounts. The label determines the pool, the parser owns units.
def labelled_money(labels):
    return rf'(?:{labels})\s*(?:은|는|이|가|:)?\s*(?:총\s*|모두\s*)?(?P<v>{MONEY})'


DEPOSIT_TOTAL = labelled_money(r'보유\s*자금|보유한\s*돈|모아서|모아\s*둔\s*돈|여[윳유]\s*(?:돈|자금)|현금')
OWN_FUNDS = labelled_money(r'자기\s*자금|전세에\s*쓸\s*돈|(?:낼|투입할|부담할|쓸)\s*수\s*있는\s*내\s*(?:돈|자금)')
SAVING_TERM = (rf'(?P<v>{DURATION})\s*(?:(?:동안|짜리|만기)(?=\s*(?:모으|저축|예치|적금|예금|납입|사용|쓸|은|는|의|이요|요|$))'
               r'|(?:동안|간)?\s*(?=넣을\s*(?:적금|예금)|적금|예금|정기\s*예금|저축|납입|모으|예치))')

def literal_clauses(text, *, reject=None):
    """Keep quote offsets stable, including decimal points and thousands separators."""
    parts = re.split(r'((?<!\d)[,.]|[,.](?!\d)|[!?;。\n])', text)
    return ''.join(' ' * len(p) if '가정' in p or (reject and reject(p)) else p for p in parts)


# "해지하지 않고", "해지할 생각은 없고": the holding stays as it is. This is not a
# negated or corrected input, so it must not discard the values around it.
_KEEPS_CONTRACT = re.compile(
    r'(?:해지|해약|중단|변경)(?:를|을|는|은)?\s*(?:'
    r'(?:하지|하진|하지는|지)\s*(?:않|말|못)[가-힣]*'
    r'|안\s*하[가-힣]*'
    r'|할\s*(?:생각|계획|마음|필요)(?:은|는|이|도)?\s*(?:전혀\s*)?없[가-힣]*)'
    r'|(?:깨|바꾸|건드리)지\s*(?:는\s*)?(?:않|말)[가-힣]*'
)


def mask_kept_contract(text):
    """Blank statements that only say the current contract is kept (same length)."""
    return _KEEPS_CONTRACT.sub(lambda m: ' ' * len(m[0]), text)


# Negating the saving itself reaches every value, wherever the numbers stand.
_PLAN_NEGATED = r'(?:저축|납입|적립|예치|가입)(?:을|를|은|는)?\s*(?:하지|하진|안\s*[하할해])|모으지\s*(?:않|못)'


def unsafe_statement(text, cues, *, always=None):
    """Whether a negation, correction or third party can touch a stated number.

    The cue matters where it is written: a clause without any number ("예금 말고
    적금으로", "부모님과 같이 살아") leaves the values in other clauses intact.
    """
    masked = mask_kept_contract(text)
    if always and re.search(always, masked):
        return True
    clauses = re.split(r'(?:(?<!\d)[,.]|[,.](?!\d)|[!?;。\n])', masked)
    return any(re.search(cues, clause) and (re.search(r'\d', clause) or re.match(rf'\s*(?:{cues})', clause))
               for clause in clauses)


def personal_funding_text(text):
    """Limit labelled personal funds to explicit, unambiguous first-party amounts."""
    from agent.profile.numeric_uncertainty import has_uncertain_numeric_expression

    if unsafe_statement(text, r'친구|부모|동생|배우자|타인|만약|이라면|라면|한다면|아니라|아닌데|말고', always=r'정정|취소'):
        return ''
    return literal_clauses(text, reject=has_uncertain_numeric_expression)


def additional_savings(text):
    """Extract the monthly budget and term of a new saving separately from a holding."""
    additional_patterns=(rf'(?:추가로|추가|별도로|별도|더)\s*(?:매달|매월|월)?\s*(?P<v>{MONEY})\s*(?:씩|까지|정도|을|를)?\s*(?:더\s*)?(?:(?P<new_term>{DURATION})\s*(?:동안|간)?\s*)?(?:저축|납입|적금|모[으을아]|가능|넣|붓)',
                         rf'(?:매달|매월|월)\s*(?P<v>{MONEY})\s*(?:씩|까지|정도|을|를)?\s*(?:더|추가로|추가)\s*(?:저축|납입|적금|모[으을아]|가능|넣|붓)')
    additional_patterns += (rf'(?:새(?:로운)?|신규)\s*적금(?:에도|에|은|는)?\s*(?:매달|매월|월)\s*(?P<v>{MONEY})\s*(?:씩|까지|정도|을|를)?\s*(?:납입|저축|적립|넣|붓)',)
    matches = [m for pattern in additional_patterns for m in re.finditer(pattern, text)]
    amounts = {parse_money(m['v']):m['v'] for m in matches}
    terms = [m['v'] for m in re.finditer(rf'(?:추가|신규|새로운)\s*적금\s*(?:기간은?|은|는|:)?\s*(?P<v>{DURATION})', text)]
    terms.extend(m['new_term'] for m in matches if m.groupdict().get('new_term'))
    periods = {parse_months(term):term for term in terms}
    facts = {key:next(iter(values.items())) for key,values in (
        ('additional_monthly_krw', amounts), ('new_term_months', periods)
    ) if len(values)==1 and None not in values}
    return facts, {m.start('v') for m in matches}


EARLY_RATE_LABEL = (
    r'(?:(?:early_termination_rate_pct|et_rate_pct)\s*=\s*|'
    r'(?:중도\s*)?(?:해지|해약)\s*(?:이율|금리)(?:은|는|이|가|:)?\s*|'
    r'(?:중도\s*)?(?:해지|해약)\s*(?:시|하면|할\s*때)(?:에는|는|에)?\s*)'
)
EARLY_RATE_IN_SOURCE = re.compile(rf'{EARLY_RATE_LABEL}(?:연\s*)?(?P<rate>\d+(?:\.\d+)?\s*%)')


def without_exit_assumption(text):
    """Only mask an isolated termination scenario, never an assumed holding."""
    return re.sub(EARLY_RATE_IN_SOURCE.pattern + r'\s*(?:으?로|라(?:고)?)?\s*가정(?:해\s*(?:줘|주세요|요|도\s*돼)|할게(?:요)?|하자|합니다)?(?=\s*(?:[.!?;,\n]|$))', ' ', text)


_GROUPED = re.compile(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?')


def _number(raw: str) -> Decimal | None:
    if ',' in raw and not _GROUPED.fullmatch(raw):
        return None
    return Decimal(raw.replace(',', ''))


def parse_money(text) -> int | None:
    """Exact won value of one explicit amount expression, or None."""
    if not isinstance(text, str):
        return None
    compact = re.sub(r'\s', '', text)
    compound = re.fullmatch(rf'({_NUMBER})억({_NUMBER})({_SUB_UNIT})원', compact)
    simple = re.fullmatch(rf'({_NUMBER})({_UNIT})?원', compact)
    try:
        if compound:
            high, low = _number(compound[1]), _number(compound[2])
            if high is None or low is None:
                return None
            value = high * UNITS['억'] + low * UNITS[compound[3]]
        elif simple:
            base = _number(simple[1])
            if base is None:
                return None
            value = base * UNITS[simple[2] or '']
        else:
            return None
    except (InvalidOperation, ValueError):
        return None
    return int(value) if 0 <= value <= MONEY_MAX and value == value.to_integral_value() else None


def parse_months(text) -> int | None:
    """Months of one explicit period (`N개월`, `N달`, `N년`, `N년 M개월`, `N년 반`), or None."""
    if not isinstance(text, str):
        return None
    compound = re.fullmatch(r'\s*(\d{1,2})\s*년\s*(?:(\d{1,2})\s*(?:개월|달)|반)\s*', text)
    if compound:
        extra = 6 if compound[2] is None else int(compound[2])
        months = int(compound[1]) * 12 + extra
        return months if extra < 12 and 1 <= months <= MAX_MONTHS else None
    m = re.fullmatch(r'\s*(\d{1,3})\s*(개월|년|달)\s*', text)
    if not m:
        return None
    months = int(m[1]) * (12 if m[2] == '년' else 1)
    return months if 1 <= months <= MAX_MONTHS else None


_TERM_FLOOR = r'(?:최소한?|적어도|못해도)'
# The quote keeps the user's own bound, so every later stage can read it back.
TERM_CONDITION = rf'(?:{_TERM_FLOOR}\s*)?{DURATION}(?:\s*이상)?'


def parse_term_condition(text) -> tuple[int, str] | None:
    """(months, 'eq' | 'gte') of a wished term such as `3년`, `3년 이상`, `최소 36개월`."""
    if not isinstance(text, str):
        return None
    m = re.fullmatch(rf'\s*(?P<floor>{_TERM_FLOOR})?\s*(?P<term>{DURATION})\s*(?P<over>이상)?\s*', text)
    months = parse_months(m['term']) if m else None
    return None if months is None else (months, 'gte' if m['floor'] or m['over'] else 'eq')


def term_operator(fact) -> str:
    """How a product term must relate to a stated term fact: equal, or at least."""
    fact = fact if isinstance(fact, dict) else {}
    condition = parse_term_condition(fact.get('quote'))
    return 'gte' if condition == (fact.get('value'), 'gte') else 'eq'


_REPLY_AMOUNT = rf'(?:(?:매달|매월|한\s*달에|월에?)\s*)?(?P<amount>{MONEY})\s*(?:정도\s*)?(?:씩\s*)?'
_REPLY_TERM = rf'(?:기간은?\s*)?(?P<term>{TERM_CONDITION})\s*(?:정도\s*)?(?:동안|간)?'
# A period that is stated but is not one usable condition: it stays an open question.
_REPLY_OPEN_TERM = (rf'(?:기간은?\s*)?(?:\d{{1,3}}\s*(?:개월|년|달)?\s*(?:에서|부터|[~～∼–-]|이나|또는|혹은)\s*{DURATION}(?:\s*(?:까지|사이|정도))*'
                    rf'|{DURATION}\s*(?:이하|이내|미만|초과)'
                    r'|(?:아직\s*|잘\s*)*(?:모르겠(?:어요|습니다|어|네요)|미정))')
_REPLY_END = (r'\s*(?:으?로\s*)?(?:이에요|예요|입니다|이요|요'
              r'|(?:저축|납입|적립|예치)?(?:할게요|하려고요|할\s*거예요|할래요|하고\s*싶어요)'
              r'|넣(?:을게요|으려고요|을\s*거예요|고\s*싶어요)|모(?:을게요|으려고요|을\s*거예요|으고\s*싶어요))?\s*[.!?。]*\s*')
_REPLY_FORMS = tuple(re.compile(rf'\s*{body}{_REPLY_END}') for body in (
    rf'{_REPLY_AMOUNT}[,，/]?\s*{_REPLY_TERM}', rf'{_REPLY_TERM}\s*[,，/]?\s*{_REPLY_AMOUNT}',
    _REPLY_AMOUNT, _REPLY_TERM, rf'{_REPLY_AMOUNT}[,，/]?\s*{_REPLY_OPEN_TERM}'))


def parse_savings_reply(text):
    """Read a whole reply to the monthly amount and/or term questions.

    The entire reply must be an amount, a term, or both, so an unrelated number
    ("월급 300만원") or an existing contract is never taken. An unusable period
    does not discard the amount stated next to it.
    """
    for form in _REPLY_FORMS:
        m = form.fullmatch(text)
        if m is None:
            continue
        found, groups = {}, m.groupdict()
        amount, term = parse_money(groups.get('amount')), parse_term_condition(groups.get('term'))
        if amount is not None:
            found['monthly_contribution_krw'] = (amount, groups['amount'])
        if term is not None:
            found['term_months'] = (term[0], groups['term'])
        return found
    return {}


def parse_monthly_savings_shorthand(text):
    """Parse a complete recurring amount and period, such as '매달 50만원 2년'."""
    pair = re.fullmatch(
        rf"\s*(?:매달|매월|월)\s*(?P<amount>{MONEY})\s*(?:씩\s*)?"
        rf"(?P<term>{DURATION})\s*(?:동안|간)?\s*(?:이에요|입니다|이요|요)?\s*[.!?。]*\s*",
        text,
    )
    if pair is None:
        return {}
    amount, months = parse_money(pair["amount"]), parse_months(pair["term"])
    if amount is None or months is None:
        return {}
    return {"monthly_contribution_krw": (amount, pair["amount"]), "term_months": (months, pair["term"])}
