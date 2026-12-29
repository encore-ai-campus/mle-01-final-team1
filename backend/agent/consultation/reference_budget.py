"""A nominal savings budget, not a verified balance or contract payment.

Keep the original approximate expression in the existing fact quote. This
module validates the *numeric* reference only; Profile owns its semantic role.
Ranges, choices, bounds and ambiguous units are not representable by one scalar.
"""
from __future__ import annotations

import re

from .amounts import MONEY, WORD_MONEY, complete_numeric_span, numeric_atoms, parse_money

SCOPE = 'template:saving_recommendation'
FIELD = 'monthly_contribution_krw'
_PREFIX = r'(?:약|대략|대충|얼추)'
_SUFFIX = r'(?:정도|내외|가량|쯤|전후|안팎|대략)'
_ESTIMATE = re.compile(
    rf'(?:(?P<prefix>(?<![가-힣]){_PREFIX})\s*)?'
    rf'(?P<amount>{MONEY}|{WORD_MONEY})(?:\s*(?P<suffix>{_SUFFIX}))?'
)
# These are numeric operators, not utterance/intent rules. Do not collapse a
# boundary, interval, choice, negative amount or compound to its midpoint.
_LEFT = re.compile(
    r'(?:[-+−－~～–—]|마이너스|음수|최소|최대|적어도)\s*$'
)
_PRIOR_RELATION = re.compile(
    rf'(?:{MONEY}|{WORD_MONEY}|\d[\d,.]*)\s*(?:부터|에서|또는|혹은|아니면|이나)\s*$'
)
_RIGHT = re.compile(
    r'^\s*(?:[-+−－~～–—]|이상|이하|초과|미만|이내|까지|부터|에서|'
    r'또는|혹은|아니면|이나\s*\d|대(?![가-힣])|대(?:예요|입니다|에요|이고))'
)


def candidates(text):
    """Return complete source spans of positive approximate won references."""
    if not isinstance(text, str):
        return []
    atoms = numeric_atoms(text)
    result = []
    for m in _ESTIMATE.finditer(text):
        if not (m['prefix'] or m['suffix']):
            continue
        a, b = m.span('amount')
        value = parse_money(m['amount'])
        if not value or not complete_numeric_span(text, a, b, atoms=atoms):
            continue
        if (_LEFT.search(text[:m.start()]) or _PRIOR_RELATION.search(text[:m.start()])
                or _RIGHT.match(text[m.end():])):
            continue
        result.append((m.start(), m.end(), value))
    return result


def estimate_value(quote):
    """Read one complete approximate expression, without accepting a bare atom."""
    if not isinstance(quote, str):
        return None
    return next((value for a, b, value in candidates(quote) if (a, b) == (0, len(quote))), None)


def budget_value(scope, field, quote):
    return estimate_value(quote) if (scope, field) == (SCOPE, FIELD) else None


def single_savings_objective(objectives, text):
    """Only a single, uniquely grounded objective owns this scalar reference."""
    if not isinstance(objectives, list) or len(objectives) != 1:
        return False
    objective = objectives[0]
    if not isinstance(objective, dict) or objective.get('scope') != SCOPE:
        return False
    quote = objective.get('quote')
    return isinstance(quote, str) and bool(quote.strip()) and text.count(quote) == 1


def budget_source_span(text, objective, quote, *, selected=None):
    """Verify the full qualified expression, within the owning current turn."""
    if not objective or text.count(objective) != 1:
        return None
    start = text.index(objective)
    end = start + len(objective)
    spans = [(a, b) for a, b, _ in candidates(text)
             if start <= a < b <= end and text[a:b] == quote]
    if selected is not None:
        if not isinstance(selected, list) or len(selected) != 2 or any(type(n) is not int for n in selected):
            return None
        return tuple(selected) if tuple(selected) in spans else None
    return spans[0] if len(spans) == 1 else None
