"""Role-aware reference presentation and bounded correction.

Input identity is the native field/path and calculation scope. Equal values
alone never authorize swapping references or stating a shared candidate term.
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import re

from .reference_forms import TOKEN

# These aliases supplement native input field metadata only. They are not
# global metric synonyms and must never be used to select by amount alone.
_INPUT_ROLE_ALIASES = {
    'monthly_debt_payment_krw': ('월 의무상환액', '기존 월 상환액', '월 의무 상환액'),
    'monthly_net_income_krw': ('실수령 소득', '월 실수령액', '월 실수령 소득',
                               '실수령 월급', '월 실수령 월급', '월급 실수령액'),
    'monthly_living_expenses_krw': ('생활비', '월 생활비'),
    'existing_monthly_contribution_krw': ('기존 저축 납입액', '기존 월 저축액'),
    'confirmed_refund_krw': ('비용 전 정산액', '비용 차감 전 정산액'),
    'deposit_total_krw': ('보유 현금', '보유 자금'),
    'emergency_reserve_krw': ('비상금', '비상자금', '남겨 둘 비상금'),
}


_STRICT_ROLE_GROUPS = (
    frozenset(('monthly_debt_payment_krw', 'monthly_net_income_krw',
               'monthly_living_expenses_krw', 'existing_monthly_contribution_krw')),
    frozenset(('deposit_total_krw', 'emergency_reserve_krw')),
)


@lru_cache(maxsize=1)
def _input_roles():
    from .input_conditions import _FIELDS
    labels = defaultdict(set)
    for field, (label, _, _) in _FIELDS.items():
        labels[re.sub(r'\s+', '', label)].add(field)
    for field, aliases in _INPUT_ROLE_ALIASES.items():
        if field in _FIELDS:
            for alias in aliases:
                labels[re.sub(r'\s+', '', alias)].add(field)
    # Whitespace-insensitive native labels; never identify an arbitrary word
    # or the generic period role as a unique input field.
    def spelling(label):
        return r'\s*'.join(re.escape(ch) for ch in label)
    pattern = re.compile(r'(?<!\w)(?P<label>' + '|'.join(spelling(x) for x in sorted(labels, key=lambda x: (-len(x), x)))
                         + r')\s*(?:은|는|이|가|[:：=])?\s*$')
    return labels, pattern


def attached_input_fields(prefix):
    labels, pattern = _input_roles()
    match = pattern.search(prefix)
    return labels[re.sub(r'\s+', '', match['label'])] if match else set()


def input_label_is_attached(item, prefix, label):
    c = item['context']
    fields = attached_input_fields(prefix)
    if c.get('field') in fields:
        return True
    # Generic period can provide grammar, not authority to swap input roles.
    if c.get('role') in ('period', 'position_period') and re.search(r'(?<!\w)기간\s*(?:은|는|이|가|[:：=])?\s*$', prefix):
        return True
    return bool(label and re.search(r'(?<!\w)' + re.escape(label) + r'\s*(?:은|는|이|가|[:：=])?\s*$', prefix))


def input_role_suffix_end(item, suffix, replacement):
    """Consume only a redundant attached role already rendered in full."""
    c = item['context']
    if c.get('source') not in ('calculation_input', 'scenario'):
        return 0
    label, literal = c.get('label'), c.get('literal')
    if c.get('source') == 'scenario' and c.get('role') == 'period':
        label = '비교 기간'
    if not isinstance(label, str) or not label or not isinstance(literal, str):
        return 0
    if label not in replacement or literal not in replacement:
        return 0
    match = re.match(r'\s*의\s*' + re.escape(label)
                     + r'(?=$|[\s.,!?;:]|(?:은|는|이|가|을|를|에|의|입니다|이고|이며)(?=$|[^\w]))', suffix)
    return match.end() if match else 0


def _input_mismatches(resolved, value):
    from .input_conditions import input_catalog
    catalog = input_catalog(resolved)
    for match in TOKEN.finditer(value):
        item = catalog.get(match.group(1))
        if not item or item['context'].get('source') != 'calculation_input':
            continue
        # A token before this one cannot lend its field label to the next.
        prefix = re.split(r'[.!?。！？\n;,]|\]\]', value[:match.start()])[-1]
        fields = attached_input_fields(prefix)
        current = item['context'].get('field')
        if len(fields) != 1 or current in fields:
            continue
        target = next(iter(fields))
        if any({current, target} <= group for group in _STRICT_ROLE_GROUPS):
            yield match, item, target


def validate_explicit_input_roles(resolved, value, *, field):
    from ..contracts import AdviceContractError
    for match, _, _ in _input_mismatches(resolved, value):
        raise AdviceContractError('INPUT_SCOPE_MISMATCH', details={
            'field': field, 'reason': 'explicit_native_input_role_mismatch', 'reference': match.group(1),
        })


def rebind_input_roles(resolved, value, declared):
    """Repair a mislabeled token only with unique same-scope typed evidence."""
    from .input_conditions import input_catalog, calculation_scope, _FIELDS
    from .calculation_inputs import numeric
    if not isinstance(value, str) or any(k not in declared for k in TOKEN.findall(value)):
        return value, []
    catalog = input_catalog(resolved)
    replacements = []
    for match, item, field in _input_mismatches(resolved, value):
        c = item['context']
        own_spec = _FIELDS.get(c.get('field'))
        target_spec = _FIELDS.get(field)
        if not own_spec or not target_spec or own_spec[1:] != target_spec[1:]:
            continue
        # Positions are distinct even within a calculation. Do not infer
        # which savings/loan position a repeated field meant.
        if c.get('position_kind') or c.get('position_index') is not None:
            continue
        scope = calculation_scope(item)
        if not scope or not all(scope[:3]):
            continue
        choices = [k for k, other in catalog.items()
                   if other['context'].get('source') == 'calculation_input'
                   and calculation_scope(other) == scope
                   and other['context'].get('field') == field
                   and not other['context'].get('position_kind')
                   and other['context'].get('position_index') is None
                   and other['context'].get('source_path') == field]
        if len(choices) != 1:
            continue
        target = catalog[choices[0]]['context']
        a, b = numeric(c.get('value')), numeric(target.get('value'))
        if a is None or a != b:
            continue
        replacements.append((match.start(), match.end(), choices[0]))
    for start, end, key in reversed(replacements):
        value = value[:start] + '[[' + key + ':v]]' + value[end:]
    return value, list(dict.fromkeys(key for _, _, key in replacements))


_TRAILING_PERIOD = re.compile(r'(?:\s*)(뒤|후|동안|간)$')
_CADENCE = re.compile(r'(?<!\w)(월|매월|매달|연)\s*$')


def normalize_input_surface(item, prefix, replacement, suffix):
    """Render exact adjacent cadence/period components once, preserving origin."""
    c = item['context']
    literal = c.get('literal')
    if c.get('source') == 'calculation_input' and c.get('role') in ('period', 'position_period'):
        label = c.get('label')
        if isinstance(label, str) and label.endswith(' 기간') and replacement.startswith(label + ' '):
            stem = label[:-len(' 기간')]
            if stem and re.search(r'(?<!\w)' + re.escape(stem) + r'\s*$', prefix):
                return prefix, replacement[len(stem):].lstrip()
    if not isinstance(literal, str) or c.get('source') != 'user_question':
        return prefix, replacement
    # If the complete source phrase is already present in the rendering,
    # remove only the immediately preceding duplicate cadence. The approved
    # phrase still carries its own provenance and original period/unit.
    if (c.get('field')=='question_monthly_amount' and re.match(r'^(?:매달|매월|월)\s*\d',literal)
            and replacement.startswith('질문에서 제시한 ')):
        prefix = re.sub(r'(?<!\w)월\s*납입액\s+$','',prefix)
    cadence = _CADENCE.search(prefix)
    if cadence:
        same = re.match(r'^(월|매월|매달|연)\s*(?=\d)', literal)
        if same and same[1] == cadence[1] and literal in replacement:
            prefix = prefix[:cadence.start()]
    if c.get('role') == 'period':
        tail = _TRAILING_PERIOD.search(literal)
        if tail and replacement.endswith(literal) and re.match(
                r'\s*' + tail[1] + r'(?=$|[\s.,!?;:은는이가을를의에도만]|입니다)', suffix):
            replacement = replacement[:-len(literal)] + literal[:tail.start()]
    return prefix, replacement


# Candidate lists are useful prose only when they actually say what the names
# represent. Do not remove or reorder refs and do not promote them to winners.
_CANDIDATE_ONLY = re.compile(r'^\s*(?:[-•]\s*)?(\[\[C[0-9]{4}(?::v)?\]\](?:\s*(?:[,·/]|및|와|과)?\s*\[\[C[0-9]{4}(?::v)?\]\])+)[.。]?\s*$')


_CANDIDATE_COPULAS = re.compile(r'^\s*(?:[-•]\s*)?(?:\[\[C[0-9]{4}(?::v)?\]\]\s*입니다[.。]\s*){2,}$')


def contextualize_candidate_lists(value):
    if not isinstance(value, str):
        return value
    result = []
    for line in value.splitlines(keepends=True):
        content = line.rstrip('\r\n')
        match = _CANDIDATE_ONLY.fullmatch(content)
        if match or _CANDIDATE_COPULAS.fullmatch(content):
            # Preserve expression form as well as identity. A full token
            # requests the normal first-body-mention caveat. Only a candidate
            # whose every occurrence was explicitly compact stays compact.
            forms = {}
            for token in TOKEN.finditer(match[1] if match else content):
                key = token.group(1)
                full = '[[' + key + ']]'
                if key not in forms or token.group() == full:
                    forms[key] = token.group()
            if len(forms) >= 2:
                content = '함께 확인할 후보는 ' + ', '.join(forms.values()) + '입니다.'
        result.append(content + line[len(line.rstrip('\r\n')):])
    return ''.join(result)


# A collective term assertion is supported only by all selected native
# options in the identified candidate group, never a coincidentally equal M.
_TERM_COLLECTIVE = re.compile(
    r'(?:(?:두|세|모든|전체|양쪽)\s*(?:상품|후보|예금|적금)(?:의|은|는|이|가)?\s*(?:모두\s*)?'
    r'(?:공통\s*|동일한\s*|같은\s*)?(?:(?:상품|가입|저축|납입)\s*)?기간'
    r'|(?:공통|동일한|같은)\s*(?:(?:상품|가입|저축|납입)\s*)?기간)'
    r'\s*(?:은|는|이|가|[:：=])?\s*$'
)


def shared_candidate_term(resolved, item, prefix):
    """Return all proved term references, or empty if the scope is ambiguous."""
    if item['kind'] != 'M' or item['payload'].get('name') != 'term_months':
        return ()
    if not _TERM_COLLECTIVE.search(prefix):
        return ()
    owner = item['internal'].get('candidate_key')
    if not owner:
        return ()
    p = item['payload']
    if p.get('unit') != 'month':
        return ()
    scope = tuple(p.get(k) for k in ('source_task_id', 'source_run_id', 'scenario_id'))
    if not scope[0] or not scope[1]:
        return ()
    group = {k for k, candidate in resolved.items.items() if candidate['kind'] == 'C'
             and tuple(candidate['payload'].get(f) for f in ('source_task_id', 'source_run_id')) == scope[:2]
             and candidate['context'].get('scenario_id') == scope[2]}
    explicit = {k for k in TOKEN.findall(prefix) if k.startswith('C')}
    if explicit:
        if not explicit <= group or owner not in explicit or len(explicit) < 2:
            return ()
        group = explicit
    else:
        count = re.search(r'(두|세|모든|전체|양쪽)\s*(?:상품|후보|예금|적금)', prefix)
        if not count or (count[1] in ('두', '양쪽') and len(group) != 2) or (count[1] == '세' and len(group) != 3):
            return ()
    if len(group) < 2 or owner not in group:
        return ()
    by_owner = defaultdict(list)
    for key, other in resolved.items.items():
        q = other['payload']
        if (other['kind'] == 'M' and other['internal'].get('candidate_key') in group
                and q.get('name') == 'term_months' and q.get('unit') == 'month'
                and tuple(q.get(f) for f in ('source_task_id', 'source_run_id', 'scenario_id')) == scope):
            by_owner[other['internal']['candidate_key']].append(key)
    if any(len(by_owner[k]) != 1 for k in group):
        return ()
    native_option = item['internal'].get('option')
    if not isinstance(native_option, dict):
        return ()
    # A selected option is already verified by the resolver. Preserve its
    # time, rate type, saving/repayment type and basis; do not merge options
    # merely because their period happens to be the same.
    fields = ('name', 'unit', 'value', 'as_of', 'value_kind', 'amount_basis', 'rate_basis')
    option_fields = ('rate_type', 'saving_type', 'repayment_type', 'disclosure_month')
    for key in (by_owner[k][0] for k in group):
        other = resolved.items[key]
        option = other['internal'].get('option')
        if (not isinstance(option, dict)
                or any(other['payload'].get(f) != p.get(f) for f in fields)
                or any(option.get(f) != native_option.get(f) for f in option_fields)):
            return ()
    return tuple(k for k in resolved.items if k in {by_owner[c][0] for c in group})


def candidate_term_claims(resolved, value, *, field):
    """Validate an explicit collective claim and return its evidence closure."""
    from ..contracts import AdviceContractError
    extra = []
    if not isinstance(value, str):
        return extra
    for match in TOKEN.finditer(value):
        item = resolved.items.get(match.group(1))
        if not item or item['kind'] != 'M' or not item['internal'].get('candidate_key'):
            continue
        if item['payload'].get('name') != 'term_months':
            continue
        prefix = re.split(r'[.!?。！？\n;]', value[:match.start()])[-1]
        if not _TERM_COLLECTIVE.search(prefix):
            continue
        refs = shared_candidate_term(resolved, item, prefix)
        if not refs:
            # Restrict rejection to explicit candidate collectives. A generic
            # 'common period' may refer to a surrounding calculation, not C.
            if re.search(r'(?:두|세|모든|전체|양쪽)\s*(?:상품|후보|예금|적금)', prefix) or len({k for k in TOKEN.findall(prefix) if k.startswith('C')}) >= 2:
                raise AdviceContractError('METRIC_LABEL_CONFLICT', details={
                    'field': field, 'reason': 'candidate_common_term_not_verified', 'reference': match.group(1),
                })
        else:
            extra.extend(refs)
    return list(dict.fromkeys(extra))
