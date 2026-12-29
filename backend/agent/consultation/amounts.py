"""Single parser for explicit Korean won amounts and periods.

Every intake path (Supervisor template intake, consultation context, consultation
scope, search amount limits, Fund argument checks) must read the same quote as the
same value; otherwise a value handed from one node to the next no longer matches
its quote and is rejected downstream. Only unambiguous forms are accepted:
`N원`, `N(억|천만|백만|십만|만|천|백|십)원` and the compound `N억 M(unit)원`.
Semantic quotes also support Sino-Korean 만원, 년 and 개월 forms.
Anything else (e.g. `3천5백만원`, malformed comma groups) is None, never a guess.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# Shared by deterministic intake, semantic review and continuation evidence.
OTHER_OWNER = r'친구|부모|어머니|아버지|동생|누나|형은|언니|배우자|남편|아내|타인'
MONEY_MAX = 10**15
MAX_MONTHS = 600
UNITS = {'': 1, '억': 10**8, '천만': 10**7, '백만': 10**6, '십만': 10**5, '만': 10**4, '천': 1000, '백': 100, '십': 10}
_UNIT = r'(?:억|천만|백만|십만|만|천|백|십)'
_SUB_UNIT = r'(?:천만|백만|십만|만|천|백|십)'
_NUMBER = r'\d[\d,]*(?:\.\d+)?'
# Simple amount; the lookbehind keeps `1.5만원`/`1,000원` from matching a suffix.
AMOUNT = rf'(?<![\d.,−－+-])(?<!\d[억천백십만])(?<!\d[억천백십만]\s){_NUMBER}(?:\s*{_UNIT})?\s*원'
# Compound first, so `1억 5천만 원` is never read as its `5천만 원` suffix.
MONEY = rf'(?<![\d.,−－+-])(?<!\d[억천백십만])(?<!\d[억천백십만]\s)(?:{_NUMBER}\s*억\s*{_NUMBER}\s*{_SUB_UNIT}\s*원|{_NUMBER}(?:\s*{_UNIT})?\s*원)'
# Compound first here too: `1년 6개월` is 18 months, never its `6개월` suffix.
DURATION = r'(?<![\d.])(?:\d{1,2}\s*년\s*(?:\d{1,2}\s*(?:개\s*월|달)|반(?![가-힣])|반(?=\s*(?:동안|짜리|만기|간|으로|이면|이|은|을)))|(?<!\d년)(?<!\d년\s)\d{1,3}\s*(?:개\s*월|년|달))'

# Bare 월 is a cadence label only outside dates and durations.
MONTHLY = r'(?:매\s*달|매\s*월|한\s*달에|(?<![\d개])월)'
_OTHER_CADENCE = r'(?:(?:매|격)\s*주|매\s*(?:일|년)|분기\s*마다|주\s*마다|하루에|일주일에|한\s*주에|주당|격\s*월)'


def nonmonthly_amount(text, quote, *, span=None):
    """A distributive suffix (씩) does not override an explicit non-monthly period."""
    literal = re.escape(quote)
    # Do not cross another figure, an explicit monthly reset or a clause break.
    gap = rf'(?:(?!{MONTHLY}|{_OTHER_CADENCE})[^\d,.!?;\n]){{0,24}}'
    if span is not None:
        return bool(re.search(rf'{_OTHER_CADENCE}{gap}$', text[:span[0]])
                    or re.match(rf'\s*(?:씩\s*)?{_OTHER_CADENCE}', text[span[1]:]))
    return bool(re.search(rf'{_OTHER_CADENCE}{gap}{literal}|{literal}\s*(?:씩\s*)?{_OTHER_CADENCE}', text))


def numeric_atoms(text):
    return [m.span() for pattern in (MONEY, DURATION, WORD_MONEY, WORD_DURATION)
            for m in re.finditer(pattern, text)]


def complete_numeric_span(text, start, end, *, atoms=None):
    """Check the original source even when a task quote starts inside a number."""
    left, right = text[:start], text[end:]
    if re.search(r'[\d−－+-]$|\d[.,]$|[−－+-]\s*$|\d\s*[억천백십만]\s*$', left):
        return False
    if re.match(r'[.,]\d', right):
        return False
    if right[:1].isdigit():
        # Adjacent, independently typed atoms ("2년25만원") still have a
        # unit boundary. Never promote an incomplete run of digits.
        if atoms is None:
            atoms = numeric_atoms(text)
        following = [text[a:b] for a, b in atoms if a == end]
        if not any(b == end for _, b in atoms) or not any(
            other.endswith('원') != text[start:end].endswith('원') for other in following
        ):
            return False
    if re.search(r'\d\s+$', left) and text[start:start+1].isdigit():
        return False
    if re.search(r'\d{4}[-./]\d{1,2}[-./]$', left) or re.match(r'[-./]\d{1,2}[-./]\d', right):
        return False
    if re.match(r'\s*반', right) and text[start:end].endswith('년'):
        return False
    if atoms is None:
        atoms = numeric_atoms(text)
    return not any(a < start < b or a < end < b for a, b in atoms)


def scoped_numeric_span(text, quote, objective=None, *, selected=None):
    """Find one intact occurrence inside its owning objective, in turn coordinates."""
    start, end = 0, len(text)
    if objective:
        if text.count(objective) != 1:
            return None
        start = text.index(objective)
        end = start + len(objective)
    if not quote or quote not in text[start:end]:
        return None
    atoms = numeric_atoms(text)
    spans = [(a, b) for a, b in atoms if start <= a and b <= end and text[a:b] == quote
             and complete_numeric_span(text, a, b, atoms=atoms)]
    if selected is not None:
        if not isinstance(selected, list) or len(selected) != 2 or any(type(n) is not int for n in selected):
            return None
        return tuple(selected) if tuple(selected) in spans else None
    return spans[0] if len(spans) == 1 else None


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

    if unsafe_statement(text, OTHER_OWNER + r'|만약|이라면|라면|한다면|아니라|아닌데|말고', always=r'정정|취소'):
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
    # A short "~로" qualifier may sit between the rate label and the value
    # ("계산 예시로", "가정으로", "임의로"); it carries no digits, so it cannot
    # skip over another figure. The looser "해지 시" label below does not get it.
    r'(?:중도\s*)?(?:해지|해약)\s*(?:이율|금리)(?:은|는|이|가|:)?\s*'
    r'(?:(?:[가-힣]{1,6}\s+)?[가-힣]{0,5}(?:으로|로)(?:는)?\s+)?|'
    r'(?:중도\s*)?(?:해지|해약)\s*(?:시|하면|할\s*때)(?:에는|는|에)?\s*)'
)
EARLY_RATE_IN_SOURCE = re.compile(rf'{EARLY_RATE_LABEL}(?:연\s*)?(?P<rate>\d+(?:\.\d+)?\s*%)')


_ASSUME = r'가정(?:해\s*(?:줘|주세요|요|도\s*돼)|할게(?:요)?|하자|합니다)?'
# A payment-day convention ("가입일에 첫 납입하고 매달 같은 날 납입한다고 가정") fixes
# how a projection is timed; with no figure it cannot posit a contract or value.
_TIMING_ASSUMPTION = re.compile(
    r'[^.!?\n]*(?:가입일|같은\s*날(?:짜)?|월초|월말|첫\s*(?:납입|입금))[^.!?\n]*(?:납입|입금|적립)'
    r'\s*(?:한다고|하는\s*것으로|했다고)\s*' + _ASSUME + r'(?=\s*(?:[.!?\n]|$))')


def without_exit_assumption(text):
    """Only mask an isolated termination scenario or a figure-free payment-day
    convention, never an assumed holding."""
    text = re.sub(EARLY_RATE_IN_SOURCE.pattern + r'\s*(?:으?로|라(?:고)?|을|를)?\s*' + _ASSUME + r'(?=\s*(?:[.!?;,\n]|$))', ' ', text)
    return _TIMING_ASSUMPTION.sub(lambda m: m[0] if re.search(r'\d', m[0]) else ' ', text)


_GROUPED = re.compile(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?')


def _number(raw: str) -> Decimal | None:
    if ',' in raw and not _GROUPED.fullmatch(raw):
        return None
    return Decimal(raw.replace(',', ''))


# Word forms are candidates for semantic interpretation only. Keep the literal
# MONEY/DURATION patterns narrow for existing extraction and registration paths.
_SINO = '일이삼사오육칠팔구'
_SINO_NUMBER = rf'[{_SINO}십백천]{{1,7}}'
WORD_MONEY = rf'(?<![가-힣\d.,]){_SINO_NUMBER}\s*만\s*원'
# Native Korean counting forms for elapsed months. Exclude cadence ("한 달에")
# and relative dates, which are not a requested investment horizon.
_ONES = ('', '한', '두', '세', '네', '다섯', '여섯', '일곱', '여덟', '아홉')
_TENS = ('', '열', '스물', '서른', '마흔', '쉰', '예순', '일흔', '여든', '아흔')
_NATIVE_MONTHS = {ten + one: t * 10 + n for t, ten in enumerate(_TENS)
                  for n, one in enumerate(_ONES) if t or n}
_NATIVE_MONTHS['스무'] = _NATIVE_MONTHS.pop('스물')
_NATIVE_COUNT = rf"(?:{'|'.join(_TENS[1:])})\s*(?:{'|'.join(_ONES[1:])})|{'|'.join(_TENS[1:] + _ONES[1:])}|스무"
WORD_DURATION = (rf'(?<![가-힣\d.,])(?:{_SINO_NUMBER}\s*(?:개\s*월|년)'
                 rf'|(?:{_NATIVE_COUNT})\s*달(?!\s*(?:에|마다|전|후|째|러|치|력|성|분)))')


def _sino_integer(word):
    """A single group below 만, with strictly descending place values."""
    total, digit, previous = 0, None, 10000
    for char in word:
        if char in _SINO:
            if digit is not None:
                return None
            digit = _SINO.index(char) + 1
        else:
            place = UNITS[char]
            if place >= previous:
                return None
            total += (digit or 1) * place
            digit, previous = None, place
    return total + (digit or 0)


def parse_money(text) -> int | None:
    """Exact won value of one explicit amount expression, or None."""
    if not isinstance(text, str):
        return None
    compact = re.sub(r'\s', '', text)
    if re.fullmatch(WORD_MONEY, text.strip()):
        number = _sino_integer(compact[:-2])
        return number * 10000 if number else None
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
    text = re.sub(r'개\s+월', '개월', text)
    if re.fullmatch(WORD_DURATION, text.strip()):
        if text.strip().endswith('달'):
            return _NATIVE_MONTHS.get(re.sub(r'\s+', '', text)[:-1])
        unit = '개월' if text.strip().endswith('개월') else '년'
        number = _sino_integer(text.strip().removesuffix(unit).strip())
        months = (number or 0) * (12 if unit == '년' else 1)
        return months if 1 <= months <= MAX_MONTHS else None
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


def written(kind, value):
    """A verified value in the one form the same parsers read back unchanged."""
    if kind == 'money':
        return f'{value}원'
    if kind == 'months':
        return f'{value}개월'
    return f'{value:g}%' if kind == 'rate' else str(value).strip()
