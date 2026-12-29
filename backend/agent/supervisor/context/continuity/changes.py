"""Which carried conditions the current follow-up message changes.

The active snapshot remembers the previous turn's exact inputs. A follow-up may
keep them silently, but it must never keep a value the user has just replaced.
Each amount and period in the message is read at its own position:

* the replaced side of "24개월 말고 12개월" / "45만원에서 30만원으로" is dropped,
* one remaining value is bound to the one carried field it can belong to,
* a relative change ("10만원 더", "절반으로"), a change without a value ("기간을
  늘려서"), a range or competing values is held: neither the previous value nor
  the literal is used, and the user is asked for the new total.

Nothing is computed or guessed here; the caller still validates every value.
"""
from __future__ import annotations

import re

from agent.consultation.amounts import DURATION, MONEY, complete_numeric_span, nonmonthly_amount, parse_money, parse_months
from agent.profile.numeric_uncertainty import uncertain_spans

# Words that name the pool or period a value belongs to. A label of a field that
# is not carried means the value is about something else and changes nothing.
_LABELS = {
    'monthly_contribution_krw': r'매달|매월|한\s*달에|(?<![가-힣])월(?!\s*(?:급|소득|수입))|납입액|저축액|저축\s*금액',
    'monthly_budget_krw': r'매달|매월|한\s*달에|(?<![가-힣])월(?!\s*(?:급|소득|수입))|납입액|저축액|저축\s*금액|예산',
    'deposit_total_krw': r'전체|총|보유|목돈|여[윳유]|가진\s*(?:돈|자금)|현금|통장|원금|예치',
    'emergency_reserve_krw': r'비상금|비상\s*자금',
    'target_amount_krw': r'목표',
    'initial_savings_krw': r'모은|모아\s*[둔놓]|기존\s*저축',
}
_OTHER_MONEY = (r'월\s*급|급여|연봉|소득|수입|실수령|생활비|지출|대출|보증금|전세|이자|세금|지원금|한도|'
                r'만기\s*(?:금|수령)|우대|수수료|최소|최대\s*납입')
_OTHER_MONTHS = r'거주|재직|근속|나이|경과|가입한\s*지|납입한\s*지'
_AMOUNT_WORD = r'금액|액수|납입액|저축액|납입금|돈|예산'
_PERIOD_WORD = r'기간|만기|개월\s*수'
_BREAK = re.compile(r'(?<!\d)[,.]|[,.](?!\d)|[!?;。\n]')

# "45만원에서 30만원으로" replaces; "1,000만원에서 비상금을 빼고" does not.
_REPLACED = re.compile(r'\s*(?:씩|짜리|동안)?\s*(?:(?:이|은|는)?\s*(?:말고|아니라|아니고|아닌|대신)|에서\s*(?:매달|매월|월)?\s*\d[\d,.]*\s*[가-힣]{1,3}\s*(?:씩)?\s*(?:으로|로)(?![가-힣])'
                       # "2년은 너무 길어. 6개월로"
                       r'|(?:은|는|이)?\s*(?:너무|좀|조금)?\s*(?:길|짧|많|적|부담|비싸)(?:어|아|으|은|고|네|다|스|서))')
_RELATIVE = re.compile(r'\s*(?:씩|만큼|정도|만)?\s*(?:을|를)?\s*(?:더|추가|늘[리려]|올[리려]|증액|연장|줄[이여]|덜|낮[추춰]|감액|단축|깎)')
_REMOVED = re.compile(r'\s*(?:씩|만큼|정도|만)?\s*(?:을|를)?\s*(?:빼|제외)')
_RELATIVE_BEFORE = re.compile(r'(?:더|추가로)\s*$')
_LOOSE = re.compile(r'\s*(?:씩|정도)?\s*(?:이상|이하|미만|초과|~|∼|-\s*\d|내외|안팎|에서\s*\S+\s*사이|(?:이나|또는|이랑|하고|나)\s*\d)')
_WITHIN = re.compile(r'\s*(?:이내|안)')
_NOT_A_TERM = re.compile(r'\s*(?:전|째|뒤에?\s*(?:시작|가입)|후에?\s*(?:시작|가입))')
_MULTIPLE = re.compile(r'(?:두|세|네|\d+)\s*배|절반|반으로|반만')
_CHANGE = (r'(?:을|를|만|은|는|도)?\s*(?:조금|좀|더|약간|많이|훨씬|\s)*'
           r'(?:바꾸|바꿔|바꿀|변경|늘[리려]|올[리려]|줄[이여]|낮[추춰]|높[이여]|길게|짧게|적게|크게|다르게|조정)')
_IMPLIED_MONTHS = re.compile(r'(?:더|좀|조금)\s*(?:길게|짧게|오래)')
_IMPLIED_MONEY = re.compile(r'(?:더|좀|조금)\s*(?:적게|많이|크게)\s*(?:넣|저축|납입|모으|모아|붓|부)')

MONTH_FIELDS = frozenset({'term_months', 'horizon_months'})


def _money_field(text, start, end, fields):
    """(field, competing) for one amount; field None means it is not ours."""
    tail = text[end:end + 14]
    if re.match(r'\s*(?:을|를|은|는)?\s*(?:비상금|비상\s*자금)', tail):
        return ('emergency_reserve_krw' if 'emergency_reserve_krw' in fields else None), False
    monthly = next((f for f in ('monthly_contribution_krw', 'monthly_budget_krw') if f in fields), None)
    if re.match(r'\s*씩', tail):
        return monthly, False
    left = text[:start]
    breaks = [m.end() for m in _BREAK.finditer(left)]
    earlier = [m.end() for m in re.finditer(MONEY, left)]
    window = left[max([0, *breaks, *earlier]):]
    found = [(m.start(), field) for field, pattern in _LABELS.items() for m in re.finditer(pattern, window)]
    found += [(m.start(), None) for m in re.finditer(_OTHER_MONEY, window)]
    if found:
        position = max(p for p, _ in found)
        nearest = {f for p, f in found if p == position}
        ours = nearest & fields
        return (next(iter(ours)) if len(ours) == 1 else None), len(ours) > 1
    if len(fields) == 1:
        # Without a label, require a short answer or an explicit change.
        if re.fullmatch(r'\s*(?:그럼|그러면)?\s*', window) or re.match(r'\s*(?:으로|로|만큼|더|만\s*더|에서|~)', tail):
            return next(iter(fields)), False
        return None, False
    if 'target_amount_krw' in fields and re.match(r'\s*(?:을|를)?\s*(?:모으|모아|만들|마련)', tail):
        return 'target_amount_krw', False
    return None, True


def _months_field(text, start, end, fields):
    left = text[:start]
    breaks = [m.end() for m in _BREAK.finditer(left)]
    if _NOT_A_TERM.match(text[end:]) or re.search(_OTHER_MONTHS, left[max([0, *breaks]):]):
        return None, False
    return (next(iter(fields)), False) if len(fields) == 1 else (None, True)


def _read(text, pattern, parser, fields, locate, ignored):
    from agent.profile.followup_evidence import unrelated_number
    values, held = {}, set()
    uncertain = list(uncertain_spans(text, review_changes=True))
    for match in re.finditer(pattern, text):
        if _REPLACED.match(text[match.end():]):
            continue
        field, competing = locate(text, match.start(), match.end(), fields)
        if unrelated_number(text, match.start(), match.end(), duration=pattern == DURATION):
            if field:
                ignored.add(field)
            continue
        if competing:
            held |= fields
        if field is None:
            continue
        value, tail = parser(match.group()), text[match.end():]
        # A directed replacement has already discarded the first side above.
        # A bare range, clipped atom or different cadence cannot replace a total.
        directed = (re.search(r'에서\s*$', text[:match.start()]) and re.match(r'\s*(?:으로|로)', tail)
                    and not re.search(r'(?:바꾸|변경하|수정하)지|않|취소', tail))
        if (not complete_numeric_span(text, *match.span())
                or (field in {'monthly_contribution_krw', 'monthly_budget_krw', 'additional_monthly_krw'}
                    and nonmonthly_amount(text, match[0]))
                or any(a < match.end() and match.start() < b and not (directed and a < match.start()
                       and kind in {'choice', 'uncertain'} and b <= match.end()) for a, b, kind in uncertain)
                or value is None or _RELATIVE.match(tail) or _LOOSE.match(tail)
                or (field != 'emergency_reserve_krw' and _REMOVED.match(tail))
                or (field == 'term_months' and _WITHIN.match(tail))
                or _RELATIVE_BEFORE.search(text[:match.start()])):
            held.add(field)
            continue
        values.setdefault(field, {})[value] = match.group()
    held |= {field for field, found in values.items() if len(found) != 1}
    return {f: next(iter(v.items())) for f, v in values.items() if f not in held}, held


def followup_changes(text, fields, *, ignored=None):
    """({field: (value, quote)}, held fields) among the carried ``fields``."""
    if not isinstance(text, str) or not text.strip():
        return {}, set()
    ignored = set() if ignored is None else ignored
    months = set(fields) & MONTH_FIELDS
    money = {f for f in fields if f.endswith('_krw')}
    changed, held = {}, set()
    if money:
        values, blocked = _read(text, MONEY, parse_money, money, _money_field, ignored)
        words = {f: _LABELS[f] for f in money if f in _LABELS}
        open_fields = money - set(values)
        for field in open_fields:
            named = rf'(?:{words[field]})\s*' if field in words else None
            if named and re.search(named + rf'(?:{_AMOUNT_WORD})?\s*' + _CHANGE, text):
                blocked.add(field)
        if not values and (re.search(rf'(?:{_AMOUNT_WORD})\s*' + _CHANGE, text) or _IMPLIED_MONEY.search(text)):
            if not blocked:
                blocked |= open_fields
        changed.update(values); held |= blocked
    if months:
        values, blocked = _read(text, DURATION, parse_months, months, _months_field, ignored)
        if not values and (re.search(rf'(?:{_PERIOD_WORD})\s*' + _CHANGE, text) or _IMPLIED_MONTHS.search(text)):
            blocked |= months
        # Only the replaced side was named: "24개월 말고 다른 기간으로".
        if not values and any(_REPLACED.match(text[m.end():]) for m in re.finditer(DURATION, text)):
            blocked |= months
        changed.update(values); held |= blocked
    if money and not (money & (set(changed) | held)) and any(
            _REPLACED.match(text[m.end():]) for m in re.finditer(MONEY, text)):
        held |= money
    for multiple in _MULTIPLE.finditer(text):
        near_period = re.search(rf'(?:{_PERIOD_WORD})(?:을|를|만|은|는|도)?\s*$', text[:multiple.start()])
        held |= (months if near_period else money) - set(changed)
    return {f: v for f, v in changed.items() if f not in held}, held


def change_question(field, label):
    code = ord(label[-1]) - 0xAC00
    label += '을' if 0 <= code < 11172 and code % 28 else '를'
    if field in MONTH_FIELDS:
        return f'{label} 몇 개월로 바꿀까요? 바꾼 뒤의 전체 기간을 알려주세요.'
    return f'{label} 얼마로 바꿀까요? 바꾼 뒤의 금액을 알려주세요.'
