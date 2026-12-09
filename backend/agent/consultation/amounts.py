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
DURATION = r'(?<![\d.])\d{1,3}\s*(?:개월|년|달)'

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
    """Months of one explicit period (`N개월`, `N달`, `N년`), or None."""
    if not isinstance(text, str):
        return None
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
