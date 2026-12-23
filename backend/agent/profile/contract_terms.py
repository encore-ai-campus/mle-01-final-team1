"""Labelled terms of one contract stated in a standalone registration request.

Only the explicit registration path may use this: the caller has already ruled
out several contracts, new products, advice and hypothetical statements. Every
value needs its own label in the text; competing values are left unset.
"""
from __future__ import annotations

from datetime import date
import re

from agent.consultation.amounts import MONEY, parse_money

_DATE = r'(?<!\d)(?:\d{4}-\d{1,2}-\d{1,2}|\d{4}\s*[./]\s*\d{1,2}\s*[./]\s*\d{1,2}|\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)(?!\d)'
_PARTICLE = r'\s*(?:은|는|이|가|:)?\s*'
_RATE = r'(?P<v>\d{1,2}(?:\.\d+)?\s*%)(?!\s*p)'


def _date(text):
    try:
        return date(*(int(x) for x in re.findall(r'\d+', text))).isoformat()
    except ValueError:
        return None


def _rate(text):
    return float(text.rstrip('%').strip())


# Alternatives are tried in order; a "~일" label is more specific than a suffix.
_RATE_TERM = ('annual_rate_pct', '%/year', _rate, (
    rf'(?:약정|계약|기본)\s*(?:금리|이율|이자율){_PARTICLE}(?:연\s*)?{_RATE}',
    rf'(?:(?<![가-힣])연\s*(?:금리|이율|이자율)?|(?<![가-힣])(?:금리|이율|이자율)){_PARTICLE}(?:연\s*)?{_RATE}',
))
_DATE_TERMS = (
    ('opened_at', 'date', _date, (
        rf'(?:가입|개설|시작|실행)\s*일(?:자)?{_PARTICLE}(?P<v>{_DATE})',
        rf'(?P<v>{_DATE})\s*(?:에|부터)?\s*(?:가입|개설|시작|실행)(?!\s*일)',
    )),
    ('maturity_date', 'date', _date, (
        rf'만기\s*일(?:자)?{_PARTICLE}(?P<v>{_DATE})',
        rf'(?P<v>{_DATE})\s*(?:에|이|가)?\s*만기(?!\s*일)',
    )),
)
_MONTHLY = ('monthly_contribution_krw', 'KRW/month', parse_money, (
    rf'(?<![가-힣])(?:매달|매월|월)\s*(?:납입액\s*)?{_PARTICLE}(?P<v>{MONEY})',
))
_TERMS = {
    'savings': (_MONTHLY, _RATE_TERM, *_DATE_TERMS),
    'deposit': (_RATE_TERM, *_DATE_TERMS),
    'loan': (_RATE_TERM, *_DATE_TERMS),
}


def _unique(text, patterns, parser):
    for pattern in patterns:
        found = [(parser(m['v']), m['v']) for m in re.finditer(pattern, text)]
        if found:
            # An unreadable or competing value is not resolved by picking one.
            return found[0] if found[0][0] is not None and len({v for v, _ in found}) == 1 else None
    return None


def standalone_contract_terms(text, kind, turn_id):
    out = {}
    for field, unit, parser, patterns in _TERMS.get(kind, ()):
        pair = _unique(text, patterns, parser)
        if pair:
            out[field] = {'value': pair[0], 'quote': pair[1], 'source': 'user_reported',
                          'source_turn_id': turn_id, 'unit': unit}
    if {'opened_at', 'maturity_date'} <= out.keys() and out['maturity_date']['value'] <= out['opened_at']['value']:
        del out['opened_at'], out['maturity_date']
    return out
