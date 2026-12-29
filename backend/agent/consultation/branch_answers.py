"""Read a natural reply that names the strategy each value belongs to.

"소액 저축은 11만 원, 고액 저축은 33만 원" answers one question in each branch.
A value is accepted only when its branch is named once, the clause holds one
value of the asked kind, and that branch asks for one such value. Everything
else stays pending. Explicit comparison budgets are not contributions.
"""
from __future__ import annotations

import re

from agent.profile.numeric_uncertainty import uncertain_spans

from .amounts import DURATION, MONEY, OTHER_OWNER, complete_numeric_span, nonmonthly_amount, parse_money, parse_months

_UNSURE = re.compile(rf'가정|만약|라면|다면|{OTHER_OWNER}|모르|몰라|않|안\s*(?:하|할|해)|못|취소|바꾸지|하지\s*마')
_CORRECTION = re.compile(r'아니라|아닌데|아니고|말고|정정|수정|대신|변경')
_RATE = r'(?<![\d.])\d+(?:\.\d+)?\s*%'


def branch_labels(scenario_state):
    """Every strategy of the consultation that has its own visible name."""
    rows = (scenario_state or {}).get('scenarios') or []
    labels = {row.get('id'): row['label'].strip() for row in rows
              if isinstance(row, dict) and isinstance(row.get('label'), str) and row['label'].strip()}
    return {sid: label for sid, label in labels.items() if list(labels.values()).count(label) == 1}


def _clauses(text, labels):
    """scenario ID -> the words that follow its name, up to the next name."""
    found = {}
    for sid, label in labels.items():
        pattern = r'(?<![\w가-힣])' + r'\s*'.join(re.escape(part) for part in label.split())
        spots = list(re.finditer(pattern, text))
        if len(spots) > 1:
            return {}
        if spots:
            found[sid] = spots[0]
    order = sorted(found.items(), key=lambda row: row[1].start())
    if any(a.end() > b.start() for (_, a), (_, b) in zip(order, order[1:])):
        return {}
    ends = [spot.start() for _, spot in order[1:]] + [len(text)]
    return {sid: text[spot.end():end] for (sid, spot), end in zip(order, ends)}


def _single(kind, field, clause):
    from .field_labels import choice_code
    if kind == 'choice':
        code = choice_code(field, clause)
        return None if code is None else (code, clause.strip()[:500])
    pattern, parser = {'money': (MONEY, parse_money), 'months': (DURATION, parse_months),
                       'rate': (_RATE, lambda raw: float(raw.rstrip('%')))}.get(kind, (None, None))
    if pattern is None:
        return None
    spots = list(re.finditer(pattern, clause))
    if len(spots) != 1:
        return None
    match, = spots
    if not complete_numeric_span(clause, *match.span()):
        return None
    if any(a < match.end() and match.start() < b for a, b, _ in uncertain_spans(clause)):
        return None
    if field in {'monthly_contribution_krw', 'additional_monthly_krw'} and nonmonthly_amount(clause, match[0]):
        return None
    value = parser(match[0])
    return None if value is None else (value, match[0])


def _comparison_basis(rows, labels, text):
    """Only an explicitly common input to two alternatives, never an allocation."""
    if len(labels) != 2 or None in labels:
        return {}
    for field, role, pattern, parser in (
        ('monthly_budget_krw', r'월\s*(?:저축\s*)?예산', MONEY, parse_money),
        ('horizon_months', r'(?:평가|비교)\s*기간', DURATION, parse_months),
    ):
        # Compare the raw field before canonicalization: a contribution is
        # an actual task input and cannot be derived from a pooled budget.
        asked = [q for q in rows if field in q['fields']]
        if len(asked) != 2 or {q.get('scenario_id') for q in asked} != set(labels):
            continue
        match = re.fullmatch(
            rf'\s*(?:두\s*(?:대안|전략|시나리오|안)(?:의|은|을)?\s*)?공통\s*{role}'
            rf'\s*(?:은|는|을|를|:)?\s*(?P<quote>{pattern})\s*(?:으로|로)\s*비교(?:해\s*(?:줘|주세요))?[.!]?\s*',
            text,
        )
        if match and complete_numeric_span(text, *match.span('quote')):
            value = parser(match['quote'])
            if value is not None:
                return {(q['id'], field): (value, match['quote']) for q in asked}
    return {}


def named_branch_answers(rows, scenario_state, text):
    """(question ID, field) -> (value, quote) for unambiguous named clauses."""
    from .context import canonical, field_info
    labels = branch_labels(scenario_state)
    clauses = _clauses(text, labels)
    if not clauses and len((scenario_state or {}).get('scenarios') or []) == len(labels):
        return _comparison_basis(rows, labels, text)
    out = {}
    for sid, clause in clauses.items():
        if _UNSURE.search(clause):
            continue
        asked = [(q['id'], f, field_info(f)[1]) for q in rows if q.get('scenario_id') == sid for f in q['fields']]
        revised = _CORRECTION.search(clause)
        if revised:
            from agent.supervisor.context.continuity.changes import followup_changes
            fields = {canonical(f) for _, f, _ in asked if f in {
                'monthly_contribution_krw', 'term_months', 'horizon_months'
            }}
            changes, _ = followup_changes(clause, fields)
        for qid, field, kind in asked:
            # The same field asked by two tasks of one branch has one answer.
            if len({canonical(f) for _, f, k in asked if k == kind}) == 1:
                if revised:
                    pair = changes.get(field)
                else:
                    pair = _single(kind, canonical(field), clause)
                if pair is not None:
                    out[qid, field] = pair
    return out
