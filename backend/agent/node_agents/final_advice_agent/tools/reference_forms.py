"""Internal reference expression contract. Identity and source never change.

Default is contextual; :v requests a compact value. The latter is advisory:
when identity/conditions cannot be retained, use the contextual expression.
"""
from __future__ import annotations

import re

TOKEN = re.compile(r'\[\[([CMFDTSGARI][0-9]{4})(?::v)?\]\]')


def declaration_id(value):
    """Canonical identity of an already-defined reference spelling.

    Used only for bounded metadata recovery; final declarations still contain
    bare IDs and all field/scope/authority checks remain in the builder.
    """
    if not isinstance(value, str):
        return None
    match = TOKEN.fullmatch(value if value.startswith('[[') else '[[' + value + ']]')
    return match.group(1) if match else None


def canonical_tokens(text):
    """Semantic validators see exactly the same reference IDs for either form."""
    return TOKEN.sub(lambda m: '[[' + m.group(1) + ']]', text)


def compact_requested(match):
    return match.group(0).endswith(':v]]')


def input_expression(item, prefix, suffix='', *, compact=False, scenarios=(), collective=None, common_members=None):
    c = item['context']
    literal = c['literal']
    role, source = c['role'], c['source']
    if role == 'scenario_label':
        # Either the surrounding grammar or :v supplies the branch role.
        return literal if (compact or prefix.rstrip().endswith('시나리오')
                           or re.match(r'\s*(?:시나리오|전략|안)(?:\s|[은는이가을를의,.]|$)', suffix)) else c['display_text']
    if source == 'request_arithmetic':
        from .presentation_refinements import budget_value_expression
        # Keep provenance, but do not repeat an explicitly attached role.
        return budget_value_expression(item, prefix) or c['display_text']
    if source == 'user_question':
        if c.get('amount_text') and c.get('label') and re.search(
                r'(?<!\w)' + re.escape(c['label']) + r'\s*(?:(?:은|는|이|가)|[:：=])?\s*$', prefix):
            # Exact adjacent role is already expressed. Preserve provenance.
            return c['amount_text'] + ('' if re.search(r'질문|제시|말씀|사용자', prefix) else ' (질문 조건)')
        # The question value is a supplied condition, not a result. Compact
        # mode requires a clause that explicitly states its origin.
        if re.search(r'질문|제시|말씀|입력|사용자', prefix) or (compact and re.search(r'가정|조건', prefix)):
            return literal
        return c['display_text']
    from .input_conditions import _FIELDS, common_claim
    from .source_text import safe_source_text
    label = ('비교 기간' if source == 'scenario' else c.get('label') or _FIELDS.get(c.get('field'), ('계산 조건',))[0])
    common = (common_claim(prefix) and not re.search(r'반면|각각|개별|변경|차이|다르', prefix)
              if collective is None else collective)
    from .reference_semantics import input_label_is_attached
    attached = input_label_is_attached(item, prefix, label)
    if common and (c.get('common_refs') if common_members is None else common_members):
        monthly = c.get('field') in ('monthly_contribution_krw', 'new_savings_monthly_contribution_krw') and re.search(r'(?:매달|매월|월말|월초)\s*(?:말|초)?\s*$', prefix)
        suffix_has_period_role = bool(collective is True and re.match(
            r'\s*(?:은|는|이|가)\s*(?:두|세|모든|전체|양쪽|공통|동일한|같은)[^.!?\n;]{0,45}기간', suffix))
        return literal if attached or monthly or (role == 'period' and (
            '기간' in prefix or suffix_has_period_role or re.match(r'\s*(?:뒤|후|동안|간)', suffix))) else label + ' ' + literal
    # A field name already in the same clause supplies its identity. Keep a
    # scenario qualifier unless that exact branch is independently visible.
    if attached:
        sid = c.get('scenario_id')
        if sid is None:
            return literal + (' (계산 입력)' if '계산' not in prefix and '가정' not in prefix else '')
        scenario_label = next((s.get('label') for s in scenarios if s.get('id') == sid), None)
        if safe_source_text(scenario_label) and len(scenario_label) <= 120 and not any(ch in scenario_label for ch in '\n\r\t'):
            if scenario_label in prefix:
                return literal
            return literal + ' (' + scenario_label + '의 ' + ('비교 조건' if source == 'scenario' else '계산 입력') + ')'
    return c['display_text']


def difference_expression(item, prefix, format_number, default, *, compact=False):
    """A compact D is allowed only when its metric identity is already stated."""
    from .metric_display import _LABEL_ALIASES, label_for
    from .result_resolver import number
    name = item['context']['name']
    label = label_for(name)
    aliases = {label, *(alias for alias, names in _LABEL_ALIASES.items() if names == {name})}
    attached = re.search(r'(?<!\w)(?:' + '|'.join(re.escape(a) for a in sorted(aliases, key=lambda a: (-len(a), a))) + ')'
                         + r'\s*(?:의\s*)?(?:차이|차액)\s*(?:(?:은|는|이|가|[:：=])\s*)?$', prefix)
    if not attached and (not compact or label not in prefix or not re.search(r'차이|차액', prefix)):
        from .delivery_policy import exact_role_tail
        # The metric role is present, but the difference role is not.
        # Keep the difference marker, branch direction and approved value.
        if exact_role_tail(prefix, aliases) and default.startswith(label + ' 차이 '):
            return default[len(label) + 1:]
        return default
    p = item['payload']
    labels = item.get('internal', {}).get('scenario_labels', {})
    value = format_number(p['value'], p['unit'])
    if number(p['value']) > 0:
        value = '+' + value
    return (value + ' (' + labels.get(p['to_scenario_id'], '비교 전략') + ' − '
            + labels.get(p['from_scenario_id'], '기준 전략') + ', 동일 기준)')
