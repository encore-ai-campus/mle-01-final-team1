"""Target ownership for verified Fund roadmap values, not a new goal planner.

Goal IDs are opaque. A human-readable question label is used only when the
native target amount AND duration uniquely match an explicit question span.
Otherwise use the native target amount/period or a stable goal ordinal.
No translation of identifiers, new financial calculations, or state writes.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
import re

from ..contracts import AdviceContractError
from .calculation_inputs import numeric, format_value
from .source_text import safe_source_text

_MONEY = r'(?<![\d.,])(?P<n>\d{1,3}(?:,\d{3})+|\d{1,12})(?:\s*(?P<scale>억|만|천))?\s*원'
_TARGET = re.compile(r'(?<![\w])(?P<label>[가-힣A-Za-z]{1,20}(?:\s+[가-힣A-Za-z]{1,12}){0,2})\s+' + _MONEY
                     + r'\s*(?:은|는|이|가|을|를)?\s*(?P<period>\d{1,3})\s*(?P<unit>년|개월)\s*(?:뒤|후|내|동안|간|까지)')


def _amount(match):
    n = numeric(match['n'].replace(',', ''))
    if n is None:
        return None
    return n * {None: 1, '천': 1000, '만': 10000, '억': 100000000}[match['scale']]


def _question_targets(question):
    found = defaultdict(list)
    for m in _TARGET.finditer(question or ''):
        name = m['label'].strip()
        # Only copy an explicit noun phrase, not an instruction or a status.
        if (not safe_source_text(name) or len(name) > 36
                or re.search(r'^(?:월|매달|매월|현재|지금|말씀|사용자|총|앞으로)\s', name)):
            continue
        amount = _amount(m)
        months = int(m['period']) * (12 if m['unit'] == '년' else 1)
        if amount is not None and 0 < months <= 1200:
            found[(amount, Decimal(months))].append(name)
    return found


def _identity(item):
    p = item['payload']
    return (p.get('source_task_id'), p.get('source_run_id'), p.get('scenario_id'),
            item['internal'].get('alias'), p.get('evidence_ref'))


def attach_goal_context(resolved):
    """Decorate accepted M/R roadmap refs with display ownership only.

    Validate the exact path, row goal_ref, row value and matching native
    calculation input again; do not grant new result references. Preserve
    original payload and native scope even if a display name is unavailable.
    """
    groups = defaultdict(list)
    for key, item in resolved.items.items():
        if item['kind'] in ('M', 'R') and isinstance(item['payload'].get('goal_ref'), str) and item['payload']['goal_ref']:
            groups[_identity(item)].append((key, item))
    question_targets = _question_targets(resolved.question)
    for (tid, run, sid, alias, evidence_ref), items in groups.items():
        accepted = resolved.accepted.get(tid, {})
        if accepted.get('run_id') != run or accepted.get('scenario_id') != sid or not alias:
            continue
        data = accepted.get('data') or {}
        evidence = (data.get('calculation_evidence') or {}).get(evidence_ref)
        if not isinstance(evidence, dict) or evidence.get('tool') not in ('allocate_goal_budget', 'allocate_goal_schedule') or evidence.get('result_alias') != alias:
            continue
        inputs = evidence.get('inputs')
        if not isinstance(inputs, dict) or not isinstance(inputs.get('goals'), list):
            continue
        records = [r for r in data.get('calculations', []) if isinstance(r, dict)
                   and r.get('alias') == alias and r.get('evidence_ref') == evidence_ref
                   and r.get('status') == 'completed' and r.get('tool') == evidence['tool']]
        if len(records) != 1 or not isinstance(records[0].get('data'), dict):
            continue
        roadmap = records[0]['data'].get('roadmap')
        if not isinstance(roadmap, list):
            continue
        goals = [g for g in inputs['goals'] if isinstance(g, dict) and isinstance(g.get('goal_ref'), str) and g['goal_ref']]
        goal_counts = Counter(g['goal_ref'] for g in goals)
        row_counts = Counter(r.get('goal_ref') for r in roadmap if isinstance(r, dict) and isinstance(r.get('goal_ref'), str))
        period_field = 'term_months' if evidence['tool'] == 'allocate_goal_schedule' else 'months'
        pairs = Counter((numeric(g.get('target_amount_krw')), numeric(g.get(period_field))) for g in goals)
        # One input goal must map to one output row. Never disambiguate by value.
        native = {}
        for index, g in enumerate(goals):
            ref = g['goal_ref']
            if goal_counts[ref] != 1 or row_counts[ref] != 1:
                continue
            target, months = numeric(g.get('target_amount_krw')), numeric(g.get(period_field))
            pair = (target, months)
            label = None
            if target is not None and months is not None and pairs[pair] == 1:
                names = question_targets.get(pair, [])
                if len(names) == 1:
                    label = names[0]
            amount_text, period_text = format_value(g.get('target_amount_krw'), 'KRW'), format_value(g.get(period_field), 'month')
            if label:
                aliases = {label}
                # Accept a shorter explicitly occurring noun only when derived
                # from that uniquely matched label. Ambiguous aliases are
                # rejected below and never used to infer a target by amount.
                short = re.sub(r'(?:\s*비용|\s*자금|\s*목표|비)$', '', label).strip()
                if len(short) >= 2 and short != label and short in (resolved.question or ''):
                    aliases.add(short)
            else:
                aliases = set()
                label = f'목표 {index + 1}'
                if amount_text and period_text:
                    label += f'({amount_text}·{period_text})'
            native[ref] = (label, tuple(sorted(aliases, key=lambda a: (-len(a), a))))
        alias_counts = Counter(a for _, aliases in native.values() for a in aliases)
        for _, item in items:
            p = item['payload']
            ref = p.get('goal_ref')
            if not isinstance(ref, str) or ref not in native:
                continue
            path = p.get('source_path')
            match = re.fullmatch(r'data\.roadmap\.(\d+)(?:\.([a-z_]+))?', path or '')
            if not match or int(match[1]) >= len(roadmap):
                continue
            row = roadmap[int(match[1])]
            if not isinstance(row, dict) or row.get('goal_ref') != ref:
                continue
            if item['kind'] == 'M':
                if (match[2] != p.get('name') or numeric(row.get(match[2])) is None
                        or numeric(row.get(match[2])) != numeric(p.get('value'))):
                    continue
            elif match[2] is not None:
                continue
            label, aliases = native[ref]
            item['context']['goal_label'] = label
            item['internal']['goal_aliases'] = tuple(a for a in aliases if alias_counts[a] == 1)
            # R and M row ownership is now verified for this existing ref.
            # Don't promote other roadmap values or change comparison fields.
            item['internal']['goal_roadmap_verified'] = True


def goal_label(item):
    return item.get('context', {}).get('goal_label', '') if item.get('internal', {}).get('goal_roadmap_verified') else ''


def goal_qualified_label(item, label):
    target = goal_label(item)
    return target + ' ' + label if target else label


def _alias_map(resolved, keys):
    mapping = defaultdict(list)
    for key in dict.fromkeys(keys):
        item = resolved.items.get(key)
        if not item or item['kind'] != 'M' or not goal_label(item) or item['payload'].get('name') != 'monthly_allocation_krw':
            continue
        for alias in item['internal'].get('goal_aliases', ()):
            mapping[alias].append(key)
    return {alias: kk[0] for alias, kk in mapping.items() if len(kk) == 1}


def bind_goal_literals(resolved, text, declared):
    """Exact declared target + allocation role + monthly amount only.

    Allow a monthly cadence inherited by coordinated allocations in a single
    sentence, but never bind a target amount, initial balance or bare money.
    """
    aliases = _alias_map(resolved, declared)
    if not aliases or not isinstance(text, str) or len(text) > 6000:
        return text, []
    vocabulary = '|'.join(re.escape(a) for a in sorted(aliases, key=lambda a: (-len(a), a)))
    pattern = re.compile(r'(?<![\w])(?P<label>' + vocabulary + r')\s*(?:에는|에|은|는|이|가|[:：])?\s*'
                         r'(?P<cadence>월\s*|매월\s*|매달\s*)?(?P<role>배정액\s*(?:은|는|이|가|[:：])?\s*)?'
                         + _MONEY + r'(?P<permonth>\s*/\s*월)?'
                         r'(?=\s*(?:씩|을|를|으로|로|이고|이며|입니다|,|;|\.|$))')
    used = []
    # Exclude a preceding explicit different financial role; a matching target
    # and amount cannot authorize an initial/target balance assertion.
    def sentence(part):
        matches = list(pattern.finditer(part))
        monthly = any(m['cadence'] or m['role'] or m['permonth'] for m in matches)
        # A shared 월 heading and explicit allocation action can establish
        # cadence for coordinated bare amounts. Do not infer from values.
        if not monthly and re.search(r'월\s*(?:예산|배정|납입|저축|\d)', part) and re.search(r'배정|나눠|분배', part):
            monthly = True
        if not monthly or re.search(r'목표\s*금액은|초기\s*(?:자금|배정액)은|현재\s*잔액은|(?:이상|이하|미만|초과)\s*(?:배정|저축)', part):
            return part
        # A list without a per-item monthly marker needs a clear allocation
        # action and at least two native target labels.
        coordinated = len({m['label'] for m in matches}) > 1 and bool(re.search(r'배정|분배|나눠|모으|저축|적립|납입', part))
        def replace(m):
            key = aliases[m['label']]
            p = resolved.items[key]['payload']
            if not (m['cadence'] or m['role'] or m['permonth'] or coordinated):
                return m.group()
            if p.get('unit') != 'KRW/month' or _amount(m) != numeric(p.get('value')):
                return m.group()
            # Use the full target-qualified reference in place of the noun +
            # amount, avoiding a second target label in the rendered answer.
            used.append(key)
            return '[[' + key + ']]'
        # Never scan inside token syntax.
        chunks = re.split(r'(\[\[[^\[\]\n]*\]\])', part)
        for i in range(0, len(chunks), 2):
            chunks[i] = pattern.sub(replace, chunks[i])
        return ''.join(chunks)
    chunks = re.split(r'((?<=[.!?。！？])(?=\s|$)|\n+)', text)
    for i in range(0, len(chunks), 2):
        chunks[i] = sentence(chunks[i])
    return ''.join(chunks), list(dict.fromkeys(used))


def validate_goal_usage(resolved, text, *, field):
    """Reject unambiguous direct target-to-wrong-reference assertions."""
    aliases = _alias_map(resolved, resolved.items)
    if not aliases or not isinstance(text, str):
        return
    pattern = re.compile(r'(?<![\w])(?P<label>' + '|'.join(re.escape(a) for a in sorted(aliases, key=lambda a: (-len(a), a)))
                         + r')\s*(?:에는|에|의|은|는|이|가|[:：])?\s*(?:월\s*)?(?:배정액\s*(?:은|는|이|가|[:：])?\s*)?'
                         r'\[\[(?P<key>M[0-9]{4})(?::v)?\]\]')
    for m in pattern.finditer(text):
        actual = resolved.items.get(m['key'])
        expected = resolved.items[aliases[m['label']]]
        if actual and goal_label(actual) and (_identity(actual), actual['payload'].get('goal_ref')) != (_identity(expected), expected['payload'].get('goal_ref')):
            raise AdviceContractError('GOAL_SCOPE_MISMATCH', details={'field': field, 'reason': 'goal_reference_target_mismatch'})


def goal_named_in_prefix(item, prefix):
    """Only an immediately attached native target name counts."""
    aliases = item.get('internal', {}).get('goal_aliases', ())
    # Monthly cadence is part of the verified allocation role. Do not
    # generalize this attachment to other goal metrics or arbitrary words.
    cadence = r'(?:월\s*)?' if item.get('payload', {}).get('name') == 'monthly_allocation_krw' else ''
    return any(re.search(r'(?<![\w])' + re.escape(a)
                         + r'\s*(?:에는|에|의|은|는|이|가|[:：])?\s*' + cadence + r'$', prefix)
               for a in aliases)
