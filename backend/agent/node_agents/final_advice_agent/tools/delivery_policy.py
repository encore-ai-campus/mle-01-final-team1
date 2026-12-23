"""Presentation obligations over existing verified references, never new results.

Keep lexical request detection and evidence identity separate. Ambiguous names
are not silently mapped to one of several different financial metrics.
"""
from __future__ import annotations

from collections import defaultdict
import re


# Vocabulary of *result roles*, not question IDs or numeric values. Reuse the
# native display/request registries and resolve ambiguity inside a native tool.
_REQUEST_ROLES = {
    'projected_total_debt_krw': ('잔여부채', '남은부채', '남은대출잔액', '잔여대출잔액'),
    'remaining_debt_krw': ('잔여부채', '남은부채', '남은대출잔액', '잔여대출잔액'),
    'remaining_loan_principal_krw': ('잔여대출원금', '남은대출원금'),
    'total_loan_interest_krw': ('대출이자', '대출총이자', '누적대출이자', '이자'),
    'loan_total_interest_krw': ('대출이자', '대출총이자', '누적대출이자', '이자'),
    'total_interest_krw': ('대출이자', '대출총이자', '총이자', '이자'),
    'total_product_interest_krw': ('상품이자', '저축이자', '예적금이자', '이자'),
}
_DIRECTIVE = re.compile(r'비교|알려|보여|설명|계산|정리|말해|궁금|얼마|확인해')


def request_clause(question):
    """Use the final explicit request clause, not amounts in the background."""
    if not isinstance(question, str):
        return ''
    parts = re.split(r'(?<=[.!?。！？])(?=\s|$)|\n+', question)
    return next((s.strip() for s in reversed(parts) if _DIRECTIVE.search(s)), '')


def requested_metric_names(question, supported, observed):
    from .metric_display import METRIC_LABELS, _QUESTION_ALIASES
    from .semantic_rules import QUESTION_TERMS
    clause = re.sub(r'\s+', '', request_clause(question))
    if not clause:
        return ()
    supported = tuple(dict.fromkeys(supported))
    observed = set(observed)
    aliases = defaultdict(set)
    for name in supported:
        if name not in METRIC_LABELS:
            continue
        for term in (METRIC_LABELS[name], *_QUESTION_ALIASES.get(name, ()),
                     *QUESTION_TERMS.get(name, ()), *_REQUEST_ROLES.get(name, ())):
            term = re.sub(r'\s+', '', term)
            if len(term) >= 2:
                aliases[term].add(name)
    # Prefer the complete requested role over its substring (loan interest
    # vs interest, net vs gross maturity). A rate is not an interest amount.
    matches = []
    for term, names in aliases.items():
        pattern = re.escape(term) + (r'(?!율|률)' if term.endswith('이자') else '')
        for match in re.finditer(pattern, clause):
            matches.append((match.start(), match.end(), names))
    used, selected = set(), []
    for start, end, names in sorted(matches, key=lambda x: (-(x[1] - x[0]), x[0])):
        positions = set(range(start, end))
        if positions & used:
            continue
        # Mark even an ambiguous longer expression, so its shorter suffix
        # cannot accidentally select a different role.
        used.update(positions)
        choices = names if len(names) == 1 else names & observed
        if len(choices) == 1:
            selected.append((start, next(iter(choices))))
    return tuple(dict.fromkeys(name for _, name in sorted(selected)))


def requested_metric_plan(resolved, grouped, native_tool, rules):
    """Bind the request to a single accepted scope or homologous family.

    A missing role can be reported only for a known tool and proven family;
    no union of unrelated calculation children is used as authority.
    """
    from .input_conditions import calculation_families
    groups = {scope: tuple(keys) for scope, keys in grouped.items() if keys}
    families = [tuple(f) for f in calculation_families(resolved) if all(s in groups for s in f)]
    if len(groups) == 1:
        families = [tuple(groups)]
    plan = {}
    # A missing-result claim is safe only if there is one verified family
    # covering the whole accepted calculation inventory.
    if len(families) == 1 and set(families[0]) == set(groups):
        family = families[0]
        tools = {native_tool(resolved.items[k]) for scope in family for k in groups[scope]}
        if len(tools) == 1 and next(iter(tools)) in rules:
            rule = rules[next(iter(tools))]
            observed = tuple(dict.fromkeys(resolved.items[k]['payload']['name']
                                           for scope in family for k in groups[scope]))
            requested = requested_metric_names(resolved.question, (*rule.primary, *rule.supporting, *observed), observed)
            return {scope: requested for scope in family}
    # For heterogeneous calculations disambiguate against the full existing
    # result inventory, but promote only in the local accepted scope.
    names = tuple(dict.fromkeys(resolved.items[k]['payload']['name'] for keys in groups.values() for k in keys))
    requested = requested_metric_names(resolved.question, names, names)
    for scope, keys in groups.items():
        local = {resolved.items[k]['payload']['name'] for k in keys}
        plan[scope] = tuple(name for name in requested if name in local)
    return plan


def common_input_members(resolved, key):
    """Use the existing native shared-input proof, never common-by-value.

    Scenario periods are proved from all declared comparison conditions;
    native calculation coverage additionally requires an exact common family.
    """
    from .input_conditions import _FIELDS, input_catalog, shared_input_groups
    from .calculation_inputs import typed_value
    catalog = input_catalog(resolved)
    item = catalog.get(key)
    if not item or len(resolved.scenarios) < 2:
        return ()
    c = item['context']
    groups = shared_input_groups(resolved)
    expected = {s['id'] for s in resolved.scenarios}

    def full_group(group):
        return (len(group) == len(expected) and all(k in catalog for k in group)
                and {catalog[k]['context'].get('scenario_id') for k in group} == expected)

    def verified_group(group):
        if not full_group(group):
            return False
        contexts = [catalog[k]['context'] for k in group]
        first = contexts[0]
        spec = _FIELDS.get(first.get('field'))
        if not spec:
            return False
        roles = ('source', 'field', 'role', 'source_path', 'calculation_tool',
                 'position_kind', 'position_index', 'label', 'literal')
        value = typed_value(first.get('value'), spec[1])
        return (value is not None and first.get('source') == 'calculation_input'
                and all(all(other.get(f) == first.get(f) for f in roles)
                        and typed_value(other.get('value'), spec[1]) == value for other in contexts))

    direct = [tuple(g) for g in groups if key in g and verified_group(g)]
    if c.get('source') == 'calculation_input':
        return direct[0] if len(direct) == 1 else ()
    if c.get('source') != 'scenario' or c.get('role') != 'period' or c.get('field') != 'horizon_months':
        return ()
    planned = {s['id']: typed_value(s.get('horizon_months'), 'month') for s in resolved.scenarios}
    if None in planned.values() or len(set(planned.values())) != 1:
        return ()
    scenario_members = [k for k, other in catalog.items() if other['context'].get('source') == 'scenario'
                        and other['context'].get('role') == 'period' and other['context'].get('field') == 'horizon_months'
                        and other['context'].get('scenario_id') in expected]
    if not full_group(scenario_members) or key not in scenario_members:
        return ()
    if any(typed_value(catalog[k]['context'].get('value'), 'month') != planned[catalog[k]['context']['scenario_id']]
           for k in scenario_members):
        return ()
    horizons = [tuple(g) for g in groups if verified_group(g) and all(
        catalog[k]['context'].get('field') == 'horizon_months'
        and catalog[k]['context'].get('source_path') == 'horizon_months'
        and catalog[k]['context'].get('role') == 'period' for k in g)]
    # A common scenario comparison condition is not an accepted calculation
    # input. Only bridge it to calculation coverage with a unique native proof.
    if len(horizons) == 1 and all(typed_value(catalog[k]['context']['value'], 'month')
                                  == planned[catalog[k]['context']['scenario_id']] for k in horizons[0]):
        return tuple(scenario_members) + horizons[0]
    return tuple(scenario_members)


def collective_members_in_text(resolved, raw, declared):
    """Proved closure of displayed common input references for the ledger.

    Only input coverage expands; no result reference, declaration or public
    payload is changed. A common heading alone is not an input assertion.
    """
    from .input_conditions import collective_input_scope
    from .reference_forms import TOKEN
    result = set()
    for match in TOKEN.finditer(raw):
        key = match.group(1)
        if key not in declared or not key.startswith('I'):
            continue
        prefix = re.split(r'[.!?。！？\n;]', raw[:match.start()])[-1]
        if collective_input_scope(resolved, prefix, raw[match.end():]):
            result.update(common_input_members(resolved, key))
    return result


def exact_role_tail(prefix, labels):
    """Match a complete adjacent semantic role, never a substring elsewhere."""
    values = sorted({label for label in labels if isinstance(label, str) and label.strip()}, key=lambda x: (-len(x), x))
    if not values:
        return False
    pattern = '|'.join(re.escape(v) for v in values)
    return bool(re.search(r'(?<!\w)(?:' + pattern + r')\s*(?:은|는|이|가|의|[:：=])?\s*$', prefix))
