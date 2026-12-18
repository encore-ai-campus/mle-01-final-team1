"""Loss-minimizing recovery using explicit role, unit, scope and source checks.

A matching number alone is never sufficient. Only a uniquely declared native
metric with an explicit matching label, same unit and exact value can replace
an asserted result literal. A different branch, unknown number, URL, unknown
reference or unsupported claim is not accepted by this module.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re

from .input_conditions import draft_item, input_catalog
from .metric_display import _LABEL_ALIASES, metric_label
from .reference_forms import TOKEN
from .semantic_contract import metric_scope

# Arabic numeric forms only. No approximate arithmetic or rounding.
_NUM = r'-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
_RAW_VALUE = (r'(?:' + _NUM + r'\s*(?:억|만)?\s*(?:' + _NUM + r'\s*)?원(?:\s*/\s*월)?'
              r'|' + _NUM + r'\s*%p|' + _NUM + r'\s*%(?:\s*/\s*년)?'
              r'|' + _NUM + r'\s*(?:개월|년))')
_MONEY = re.compile(r'(?P<first>' + _NUM + r')\s*(?P<scale>억|만)?\s*(?P<rest>' + _NUM + r')?\s*원(?P<monthly>\s*/\s*월)?$')
_OTHER = re.compile(r'(?P<n>' + _NUM + r')\s*(?P<unit>%p|%\s*/\s*년|%|개월|년)$')
# Only asserted results. Do not transform a threshold, requested target,
# candidate eligibility constraint, or inequality into a calculated value.
_ASSERTION_END = r'(?=\s*(?:입니다|이고|이며|이고요|으로\s*(?:계산|예상|추정)|로\s*(?:계산|예상|추정)|[.,;!?。！？]|$))'


def _parse(value):
    match = _MONEY.fullmatch(value.strip())
    if match:
        try:
            first = Decimal(match['first'].replace(',', ''))
            scale = {None: 1, '만': 10000, '억': 100000000}[match['scale']]
            rest = Decimal(match['rest'].replace(',', '')) if match['rest'] else Decimal(0)
            if (match['rest'] and not match['scale']) or rest < 0 or rest >= scale or (rest and first < 0):
                return None
            n = first * scale + rest
        except (InvalidOperation, ValueError):
            return None
        return n, 'KRW/month' if match['monthly'] else 'KRW'
    match = _OTHER.fullmatch(value.strip())
    if not match:
        return None
    try:
        n = Decimal(match['n'].replace(',', ''))
    except InvalidOperation:
        return None
    unit = re.sub(r'\s+', '', match['unit'])
    if unit == '년':
        return n * 12, 'month'
    return n, {'개월': 'month', '%': '%', '%/년': '%/year', '%p': 'percentage_point'}[unit]


def _aliases(item):
    name = item['payload']['name']
    return {metric_label(item), *(label for label, names in _LABEL_ALIASES.items() if names == {name})}


def bind_result_literals(resolved, value, declared):
    if not isinstance(value, str) or len(value) > 6000:
        return value, []
    # Branch context must be unique, not inferred from a number. A literal
    # may only use references that were already declared in this field/scope.
    candidates = [key for key in dict.fromkeys(declared) if key in resolved.items
                  and resolved.items[key]['kind'] == 'M' and not resolved.items[key]['payload'].get('candidate_id')
                  and resolved.items[key]['internal'].get('tool')
                  and not resolved.items[key]['payload'].get('goal_ref')]
    if not candidates:
        return value, []
    present = TOKEN.findall(value)
    if any(draft_item(resolved, k) is None for k in present):
        return value, []
    scopes = {metric_scope(resolved.items[k]) for k in present if k in candidates}
    branch_ids = {input_catalog(resolved)[k]['context']['scenario_id'] for k in present
                  if k in input_catalog(resolved) and input_catalog(resolved)[k]['context']['role'] == 'scenario_label'}
    if len(scopes) > 1 or len(branch_ids) > 1:
        return value, []
    if scopes:
        scope = next(iter(scopes))
        candidates = [k for k in candidates if metric_scope(resolved.items[k]) == scope]
    if branch_ids:
        sid = next(iter(branch_ids))
        candidates = [k for k in candidates if resolved.items[k]['payload'].get('scenario_id') == sid]
    # A same-label collision across tools/branches stays ambiguous even if
    # one candidate's numeric value happens to match the literal.
    labels = defaultdict(list)
    for key in candidates:
        for label in _aliases(resolved.items[key]):
            if isinstance(label, str) and label and len(label) <= 100:
                labels[label].append(key)
    if not labels:
        return value, []
    # Include known conflicting longer labels in the match vocabulary. A
    # shorter suffix of a different financial role cannot be rebound.
    vocabulary = set(labels) | set(_LABEL_ALIASES)
    pattern = re.compile(r'(?<![\w])(?P<label>' + '|'.join(re.escape(s) for s in sorted(vocabulary, key=lambda x: (-len(x), x)))
                         + r')(?P<join>\s*(?:은|는|이|가|[:：=])\s*)(?P<value>' + _RAW_VALUE + r')' + _ASSERTION_END)
    used = []

    def convert(match):
        keys = labels.get(match['label'], ())
        if len(keys) != 1:
            return match.group()
        key = keys[0]
        item = resolved.items[key]
        p = item['payload']
        # If a field contains more than one calculation scope, insist on
        # independently established branch/alias identity, not label alone.
        if len({metric_scope(resolved.items[k]) for k in candidates}) > 1:
            return match.group()
        parsed = _parse(match['value'])
        if parsed is None or parsed[1] != p.get('unit'):
            return match.group()
        try:
            expected = Decimal(str(p['value']))
        except (InvalidOperation, ValueError):
            return match.group()
        if not expected.is_finite() or parsed[0] != expected:
            return match.group()
        used.append(key)
        return match['label'] + match['join'] + '[[' + key + ':v]]'

    parts = re.split(r'(\[\[[^\[\]\n]*\]\])', value)
    for i in range(0, len(parts), 2):
        parts[i] = pattern.sub(convert, parts[i])
    return ''.join(parts), list(dict.fromkeys(used))


_LOOKUP = frozenset(('product_lookup', 'policy_lookup', 'product_facts_lookup', 'policy_facts_lookup', 'info_compare'))


def repair_empty_sections(resolved, draft, summary_keys, render_text):
    """Recover a genuine verified summary-only exact lookup.

    Do not relax build_advice's section count contract or accept malformed
    drafts. Keep the exact summary, warnings and original declaration. The
    minimal section is revalidated through the normal builder and guard.
    """
    if (resolved.general or resolved.info_template not in _LOOKUP or not resolved.accepted
            or not isinstance(draft, dict) or set(draft) != {'summary', 'summary_refs', 'sections', 'warnings'}
            or draft.get('sections') != [] or not isinstance(draft.get('warnings'), list)
            or len(draft['warnings']) > 12):
        return None
    from ..contracts import AdviceContractError
    try:
        keys = summary_keys(resolved, draft)
        if not keys or not all(key in resolved.items and resolved.items[key]['kind'] in ('F', 'C') for key in keys):
            return None
        if not any(resolved.items[k]['kind'] == 'F' and resolved.items[k]['payload'].get('status') == 'verified' for k in keys):
            return None
        render_text(resolved, draft['summary'], keys, field='summary', max_len=1200, literal_refs=False)
    except AdviceContractError:
        return None
    current = deepcopy(draft)
    # All the original summary facts are retained in existing section fields.
    # Additional exact requested scalar F evidence, if any, is retained by
    # the server semantic plan (not by broadening the selected rate options).
    from .text_display import fact_label
    labels = list(dict.fromkeys(fact_label(resolved.items[k]) for k in keys if resolved.items[k]['kind'] == 'F'))
    current['sections'] = [{'title': '조회 근거', 'body': '조회 항목: ' + ' · '.join(labels), 'refs': list(keys)}]
    return current
