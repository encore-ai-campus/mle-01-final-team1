"""Savings clarification only. Preserve the comparison in the original evidence."""
import re

from .amounts import DURATION, MONEY, parse_money, parse_months

_MINIMUM = rf"(?:최소\s*{DURATION}(?:\s*이상)?|{DURATION}\s*이상)"
_UNRESOLVED = rf"(?:{DURATION}\s*(?:~|에서|또는|이나)\s*{DURATION}(?:\s*사이)?|(?:기간(?:은|이)?\s*)?(?:아직\s*)?(?:미정|몰라요|모르겠어요))"
_PERIOD = rf"(?P<period>{_MINIMUM}|{_UNRESOLVED}|(?:최대\s*)?{DURATION}(?:\s*(?:이하|미만|초과|정도|쯤|내외|이내))?)"
_AMOUNT = rf"(?:(?:매달|매월|월)\s*)?(?P<amount>{MONEY})(?:\s*씩)?"
_SEPARATOR = r"\s*[,/]?\s*"
_REPLIES = [
    re.compile(pattern + r"(?:\s*(?:동안|간|으로|요|이요|입니다))?[.!?]*")
    for pattern in (_AMOUNT + _SEPARATOR + r"(?:기간(?:은|이)?\s*)?" + _PERIOD, _PERIOD + r"(?:\s*동안)?" + _SEPARATOR + _AMOUNT, _PERIOD)
]


def savings_scope(context):
    route = (context.get('profile_preparation') or {}).get('route') or {}
    selections = route.get('selections', [])
    if selections:
        return [s.get('template_id') for s in selections] == ['saving_recommendation']
    return context.get('guided_kind') == 'savings'


def minimum_months(quote):
    if isinstance(quote, str) and re.fullmatch(_MINIMUM, quote.strip()):
        return parse_months(re.search(DURATION, quote)[0])
    return None


def minimum_requested(facts):
    row = facts.get('term_months') or {}
    months = minimum_months(row.get('quote'))
    return months is not None and months == row.get('value') and row.get('source') == 'user_reported'


def bounded_reply(text):
    """Only a whole, single-owner reply. An unsupported bound leaves the term open."""
    if not isinstance(text, str) or len(text) > 500:
        return None
    for pattern in _REPLIES:
        match = pattern.fullmatch(text.strip())
        if not match:
            continue
        period = match['period']
        if re.fullmatch(DURATION, period):
            return None  # preserve existing exact-term admission rules
        amount = match.groupdict().get('amount')
        return (parse_money(amount) if amount else None, amount, minimum_months(period), period)
    return None


def initial_bound(text):
    """Accept the same bounded reply around a single savings recommendation request."""
    parts = re.split(
        r'적금\s*(?:상품\s*)?(?:을|를|좀)?\s*추천(?:해\s*(?:줘요?|주세요|주실래요)|받고\s*싶어요)?[.?!,]*',
        text,
    )
    if len(parts) != 2:
        return None
    before, after = parts
    after = re.sub(r'^\s*기간(?:은|이)?\s*', '', after)
    return bounded_reply(f'{before.strip()} {after.strip()}')
