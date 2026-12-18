"""Request-local input conditions, separate from verified result evidence.

I references are display-only input quotations. They never enter the result
resolver inventory, a metric, a comparison row or frontend evidence payload.
The same catalogue is rebuilt from the same accepted state by Output Guard.
"""
from __future__ import annotations

import re
from collections import defaultdict

from ..contracts import AdviceContractError
from .source_text import safe_source_text
from .goal_targets import goal_label
from .calculation_inputs import (EXTRA_FIELDS, NESTED_FIELDS, fair_fields, format_value,
                                 label_for_input, numeric, path_text)

MAX_INPUT_REFS = 64
# Typed spans only. Do not expose arbitrary numeric substrings, dates, IDs,
# raw profile fields, phone numbers or other identifiers.
_QUESTION_SPAN = re.compile(
    r'(?P<age>만\s*\d{1,3}\s*세)'
    r'|(?P<rate>연\s*\d{1,3}(?:\.\d+)?\s*%)'
    r'|(?P<period>(?<![\d.,])\d{1,3}\s*(?:개월|년)(?:\s*(?:뒤|후|동안|간))?)'
    r'|(?P<money>(?<![\w])(?:월\s*(?:납입액|저축액|예산|여유자금|상환액)?|매달(?:\s*(?:말|초))?|매월(?:\s*(?:말|초))?|원금|목표\s*금액|대출\s*잔액|전세\s*보증금|자기\s*(?:자금|돈))\s*'
    r'(?:\d[\d,]*(?:\.\d+)?\s*(?:억|만|천)?\s*원))'
)
# Only financial calculation inputs already bound to a surviving M result.
# No wholesale copy of intent.supplied_values, profile or arbitrary payloads.
_FIELDS = {
    'horizon_months': ('전망 기간', 'month', 'period'),
    'months': ('목표 계산 기간', 'month', 'period'),
    'loan_term_months': ('대출 상환 기간', 'month', 'period'),
    'term_months': ('계산 기간', 'month', 'period'),
    'after_term_months': ('변경 후 기간', 'month', 'period'),
    'target_period_months': ('목표 기간', 'month', 'period'),
    'annual_rate_pct': ('연 금리', '%', 'rate'),
    'loan_annual_rate_pct': ('대출 연 금리', '%', 'rate'),
    'tax_rate_pct': ('세율', '%', 'rate'),
    'monthly_contribution_krw': ('월 납입액', 'KRW', 'money'),
    'principal_krw': ('원금', 'KRW', 'money'),
    'deposit_principal_krw': ('예금 원금', 'KRW', 'money'),
    'target_amount_krw': ('목표 금액', 'KRW', 'money'),
    'prepayment_krw': ('조기상환액', 'KRW', 'money'),
    'loan_fees_krw': ('대출 수수료', 'KRW', 'money'),
    'prepayment_fee_krw': ('조기상환 수수료', 'KRW', 'money'),
    'existing_monthly_contribution_krw': ('기존 월 저축 납입액', 'KRW', 'money'),
    'monthly_reserve_krw': ('월 예비비', 'KRW', 'money'),
    'monthly_free_budget_krw': ('월 가용 예산', 'KRW', 'money'),
    'monthly_payment_budget_krw': ('월 상환 예산', 'KRW', 'money'),
}


_FIELDS.update(EXTRA_FIELDS)
_FIELDS.update(NESTED_FIELDS)


def _decimal(value):
    return numeric(value)


def _format(value, unit):
    return format_value(value, unit)


def _label_ok(label):
    return safe_source_text(label) and len(label) <= 120 and not any(c in label for c in '\n\r\t')


def period_months(phrase):
    match = re.fullmatch(r'(\d{1,3})\s*(개월|년)(?:\s*(뒤|후|동안|간))?', phrase)
    return int(match.group(1)) * (12 if match.group(2) == '년' else 1) if match else None


def collect_input_conditions(resolved):
    """Build stable typed I refs from question, native scenario and bound inputs."""
    if resolved.general:
        return {}
    catalog = {}
    signatures = set()
    position_ids = {}

    def add(source, role, phrase, display_text, *, sid=None, task_id=None, alias=None, field=None, value=None,
            run_id=None, tool=None, path=None, position_kind=None, position_index=None, label=None):
        if len(catalog) >= MAX_INPUT_REFS or not _label_ok(phrase) or not _label_ok(display_text):
            return
        sig = (source, role, phrase, sid, task_id, run_id, alias, field, path)
        if sig in signatures:
            return
        signatures.add(sig)
        key = f'I{len(catalog) + 1:04d}'
        catalog[key] = {'kind': 'I', 'payload': {}, 'internal': {}, 'context': {
            'source': source, 'role': role, 'literal': phrase, 'display_text': display_text,
            'scenario_id': sid, 'source_task_id': task_id, 'calculation_alias': alias,
            'field': field, 'value': value, 'source_run_id': run_id, 'calculation_tool': tool,
            'source_path': path, 'position_kind': position_kind, 'position_index': position_index, 'label': label,
        }}

    question = resolved.question or ''
    for match in _QUESTION_SPAN.finditer(question):
        if len(catalog) >= 12:  # reserve space for native scenario/calculation refs
            break
        role = match.lastgroup
        phrase = match.group().strip()
        value = period_months(phrase) if role == 'period' else None
        # Preserve the original wording, but qualify it as a question condition,
        # not independently established age, market rate, or calculated result.
        if role == 'age' and int(re.search(r'\d+', phrase).group()) > 150:
            continue
        if role == 'period' and (value is None or not 0 < value <= 1200):
            continue
        if role == 'money':
            if re.match(r'(?:월\s*|매달|매월)', phrase):
                field = 'question_monthly_amount'
            else:
                field = 'question_money'
        else:
            field = None
        add('user_question', role, phrase, '질문에서 제시한 ' + phrase, value=value, field=field)

    scenario_labels = {}
    for scenario in resolved.scenarios:
        sid, label = scenario['id'], scenario.get('label')
        if _label_ok(label):
            scenario_labels[sid] = label
            add('scenario', 'scenario_label', label, '시나리오 ' + label, sid=sid)
        horizon = scenario.get('horizon_months')
        formatted = _format(horizon, 'month')
        if formatted:
            prefix = '시나리오 ' + scenario_labels[sid] + '의 ' if sid in scenario_labels else '시나리오 '
            add('scenario', 'period', formatted, prefix + '비교 기간 ' + formatted,
                sid=sid, field='horizon_months', value=horizon)

    # A surviving M establishes the exact accepted calculation identity. Read
    # only its bound evidence record; never use unrelated raw calculations.
    records = {}
    for item in resolved.items.values():
        if item['kind'] != 'M':
            continue
        p, internal = item['payload'], item['internal']
        tid, run, alias, sid = p.get('source_task_id'), p.get('source_run_id'), internal.get('alias'), p.get('scenario_id')
        tool = internal.get('tool') or ('allocate_goal_budget' if goal_label(item) else None)
        if not alias or not tool or p.get('candidate_id'):
            continue
        scope = (tid, run, alias, sid, tool, p.get('evidence_ref'))
        if scope in records:
            continue
        accepted = resolved.accepted.get(tid, {})
        if accepted.get('run_id') != run or accepted.get('scenario_id') != sid:
            continue
        evidence = (accepted.get('data') or {}).get('calculation_evidence') or {}
        record = evidence.get(p.get('evidence_ref')) if isinstance(evidence, dict) else None
        if not isinstance(record, dict) or record.get('result_alias') != alias or record.get('tool') != tool:
            continue
        if isinstance(record.get('inputs'), dict):
            records[scope] = record['inputs']
    for scope, value in fair_fields(((key, key[4], inputs) for key, inputs in records.items()), _FIELDS):
        if len(catalog) >= MAX_INPUT_REFS:
            break
        tid, run, alias, sid, tool, _ = scope
        _, unit, role = _FIELDS[value.field]
        label = label_for_input(value.field, _FIELDS, position_kind=value.position_kind,
                                position_index=value.position_index, multiple=value.multiple)
        formatted = _format(value.value, unit)
        if formatted is None:
            continue
        prefix = ('시나리오 ' + scenario_labels[sid] + '의 ' if sid in scenario_labels else '') + '계산 입력 '
        add('calculation_input', role, formatted, prefix + label + ' ' + formatted,
            sid=sid, task_id=tid, alias=alias, field=value.field, value=value.value, run_id=run, tool=tool,
            path=path_text(value.path), position_kind=value.position_kind, position_index=value.position_index, label=label)
        if value.position_kind and value.position_index is not None:
            # Identity is used only to decide whether nested input paths can
            # be described as common. Never expose the raw identifier.
            positions = records[scope].get(value.position_kind, [])
            if isinstance(positions, list) and value.position_index < len(positions):
                position = positions[value.position_index]
                identity = position.get('position_id') if isinstance(position, dict) else None
                # add() may have skipped a duplicate or an unsafe value.
                for item in reversed(tuple(catalog.values())):
                    c = item['context']
                    if (c.get('source_task_id'), c.get('source_run_id'), c.get('calculation_alias'),
                            c.get('scenario_id'), c.get('source_path')) == (tid, run, alias, sid, path_text(value.path)):
                        if isinstance(identity, str) and identity:
                            item['internal']['position_identity'] = position_ids.setdefault(identity, len(position_ids) + 1)
                        break
    return catalog


def input_catalog(resolved):
    return getattr(resolved, 'input_conditions', {})


def draft_item(resolved, key):
    return resolved.items.get(key) or input_catalog(resolved).get(key)


def has_draft_ref(resolved, key):
    return isinstance(key, str) and draft_item(resolved, key) is not None


def calculation_scope(item):
    """Native execution identity, not a guessed template or matching value."""
    if item['kind'] == 'I':
        c = item['context']
        if c.get('source') != 'calculation_input':
            return None
        return (c.get('source_task_id'), c.get('source_run_id'), c.get('calculation_alias'), c.get('scenario_id'))
    p, internal = item['payload'], item['internal']
    if item['kind'] != 'M' or p.get('candidate_id') or not internal.get('tool') or not internal.get('alias'):
        return None
    return (p.get('source_task_id'), p.get('source_run_id'), internal['alias'], p.get('scenario_id'))


def calculation_families(resolved):
    """Match one homologous accepted calculation per branch.

    When there are multiple children in a branch, only explicit template
    bindings are sufficient. A direct_stage hint is not a child binding.
    Ambiguous repeated template/tool pairs and incomplete branches stay local.
    This is presentation grouping, not authorization of numeric comparison.
    """
    sids = [s['id'] for s in resolved.scenarios]
    hierarchy = getattr(resolved, 'advice_hierarchy', {})
    synthesis = hierarchy.get('synthesis', {})
    if (len(sids) < 2 or synthesis.get('coverage') == 'partial'
            or synthesis.get('native_contract') in ('layout_rejected', 'identity_or_coverage_rejected')):
        return ()
    tools = defaultdict(set)
    for item in resolved.items.values():
        scope = calculation_scope(item)
        if scope and scope[3] in sids:
            accepted = resolved.accepted.get(scope[0], {})
            if accepted.get('run_id') == scope[1] and accepted.get('scenario_id') == scope[3]:
                tools[scope].add(item['internal']['tool'])
    counts = {sid: sum(scope[3] == sid for scope in tools) for sid in sids}
    groups = defaultdict(lambda: defaultdict(list))
    for scope, toolset in tools.items():
        if len(toolset) != 1:
            continue
        task, _, _, sid = scope
        matches = []
        for branch in hierarchy.get('branches', []):
            if branch.get('scenario_id') != sid:
                continue
            for evaluation in branch.get('evaluations', []):
                if task in evaluation.get('task_ids', []):
                    matches.append((evaluation.get('binding'), evaluation.get('template_id')))
        if len(matches) != 1:
            continue
        binding, template = matches[0]
        if binding == 'explicit' and template:
            family = (binding, template, next(iter(toolset)))
        elif all(n == 1 for n in counts.values()) and binding in ('direct_stage', 'unbound'):
            family = (binding, template if binding == 'direct_stage' else None, next(iter(toolset)))
        else:
            continue
        groups[family][sid].append(scope)
    return tuple(tuple(by_sid[sid][0] for sid in sids) for by_sid in groups.values()
                 if all(len(by_sid.get(sid, ())) == 1 for sid in sids))


def shared_input_groups(resolved):
    """Equal typed inputs with the same field/path and proven branch ownership.

    The full I inventory stays in the resolver. A group contains original IDs,
    not synthetic input/result refs. Nested targets additionally require the
    same native position identity; equal indices alone are insufficient.
    """
    cached = getattr(resolved, '_shared_input_groups', None)
    if cached is not None:
        return cached
    catalog = input_catalog(resolved)
    by_scope = defaultdict(lambda: defaultdict(list))
    for key, item in catalog.items():
        scope = calculation_scope(item)
        if scope is None:
            continue
        c = item['context']
        identity = item['internal'].get('position_identity')
        if c.get('position_kind') and not identity:
            continue
        signature = (c.get('field'), c.get('role'), c.get('source_path'), c.get('position_kind'),
                     c.get('position_index'), identity, c.get('label'), c.get('literal'))
        by_scope[scope][signature].append(key)
    groups = []
    for family in calculation_families(resolved):
        maps = [by_scope[scope] for scope in family]
        for signature, first in maps[0].items():
            if len(first) != 1 or not all(len(m.get(signature, ())) == 1 for m in maps):
                continue
            members = tuple(m[signature][0] for m in maps)
            groups.append(members)
            for key in members:
                catalog[key]['context']['common_refs'] = members
    resolved._shared_input_groups = tuple(groups)
    return resolved._shared_input_groups


# Positive, explicit collective phrasing. Merely mentioning a common feature
# or several scenarios in a question does not establish a common assertion.
_COMMON_MARKER = re.compile(
    r'(?:공통|동일한|같은)\s*(?:계산\s*)?(?:입력\s*)?(?:조건|기간|(?:월\s*)?납입액|금리|가정|결과|지표)|'
    r'(?:모든|전체|양쪽|두|세|각)\s*(?:전략|시나리오|계산|저축안|안)\s*(?:에서|의|은|는|이|가)?\s*(?:모두|공통|동일|같)|'
    r'(?:전략|시나리오|계산|저축안|안)\s*(?:모두|공통으로)'
)
_COMMON_NEGATION = re.compile(r'공통(?:으로)?\s*(?:아니|않)|동일(?:하지|한\s*것이)\s*않|같지\s*않|서로\s*다르')


def common_claim(text):
    return bool(_COMMON_MARKER.search(text) and not _COMMON_NEGATION.search(text) and not re.search(r'[?？]', text))


def _collective_prefix(resolved, prefix):
    if not common_claim(prefix):
        return False
    tail = prefix[list(_COMMON_MARKER.finditer(prefix))[-1].end():]
    if re.search(r'반면|각각|개별|변경|차이|다르', tail):
        return False
    if any(s.get('label') and s['label'] in tail for s in resolved.scenarios):
        return False
    return not any(input_catalog(resolved).get(key, {}).get('context', {}).get('role') == 'scenario_label'
                   for key in re.findall(r'\[\[(I[0-9]{4})(?::v)?\]\]', tail))


def context_view(resolved):
    """One value/role/path for a shared input, with all original member IDs."""
    catalog = input_catalog(resolved)
    groups = shared_input_groups(resolved)
    index = {key: group for group in groups for key in group}
    result = []
    for key, item in catalog.items():
        c = item['context']
        group = index.get(key)
        if group and key != group[0]:
            continue
        entry = {'ref': key, 'value_text': c['literal'], **{
            name: c[name] for name in ('source', 'role', 'scenario_id', 'source_task_id',
                                      'calculation_alias', 'field', 'source_run_id', 'calculation_tool', 'source_path',
                                      'position_kind', 'position_index', 'label') if c.get(name) is not None}}
        if group:
            # ref remains a real I key. members supplies every original ID;
            # local branch attribution must select that branch's member.
            for name in ('scenario_id', 'source_task_id', 'source_run_id', 'calculation_alias'):
                entry.pop(name, None)
            entry['members'] = [[member, catalog[member]['context']['scenario_id'],
                                 catalog[member]['context']['source_task_id'],
                                 catalog[member]['context']['calculation_alias']] for member in group]
        result.append(entry)
    return result


def scenario_ref(resolved, sid):
    return next((k for k, item in input_catalog(resolved).items()
                 if item['context']['role'] == 'scenario_label' and item['context']['scenario_id'] == sid), None)


def period_ref(resolved, key):
    """Associate a calculation's own horizon, not a different branch's input."""
    item = resolved.items.get(key)
    if not item or item['kind'] not in ('M', 'D') or item['payload'].get('candidate_id'):
        return None
    p, internal = item['payload'], item['internal']
    if item['kind'] == 'D':
        # Differences must use the same period from both already-verified M refs.
        source_keys = [next((k for k, v in resolved.items.items() if v['kind'] == 'M' and v['payload'] == metric), None)
                       for metric in p.get('source_metrics', [])]
        periods = [period_ref(resolved, k) if k else None for k in source_keys]
        return periods[0] if periods and periods[0] and len(set(periods)) == 1 else None
    tid, alias = p.get('source_task_id'), internal.get('alias')
    catalog = input_catalog(resolved)
    own = [(k, x['context']) for k, x in catalog.items()
           if x['context']['role'] == 'period' and x['context']['source'] == 'calculation_input'
           and x['context']['source_task_id'] == tid and x['context']['calculation_alias'] == alias and alias
           and x['context'].get('source_run_id') == p.get('source_run_id')
           and x['context']['scenario_id'] == p.get('scenario_id')
           and not x['context'].get('position_kind')]
    # Horizon describes a projection; term describes a maturity/schedule.
    period_priority = {name: index for index, name in enumerate(('horizon_months', 'months', 'term_months', 'target_period_months', 'after_term_months', 'loan_term_months'))}
    own.sort(key=lambda row: period_priority.get(row[1]['field'], len(period_priority)))
    # A planned scenario horizon alone does not establish the horizon of a
    # particular calculation. Keep it in the I catalogue but never attach it
    # automatically to a result whose native input period was not verified.
    if not own:
        return None
    key, condition = own[0]
    # Prefer the user's matching expression (e.g. '1년 뒤') to avoid changing
    # the temporal framing. Only if the actual bound period is the same.
    questions = [(k, x['context']) for k, x in catalog.items()
                 if x['context']['source'] == 'user_question' and x['context']['role'] == 'period'
                 and x['context']['value'] == condition['value']
                 and x['context']['literal'].endswith(('뒤', '후'))]
    # Prefer a genuinely unique user duration. Ambiguous multiple
    # question mentions cannot be assigned to a calculation by value alone.
    questions.sort(key=lambda row: (not row[1]['literal'].endswith(('뒤', '후')),))
    return questions[0][0] if len(questions) == 1 else key


_PERIOD_LITERAL = re.compile(r'(?<![\w\d.,])(?P<n>\d{1,3})\s*(?P<unit>개월|년)(?P<when>\s*(?:뒤|후|동안|간))?(?![\d.,])')
_CONDITION_NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
_CONDITION_VALUE = re.compile(r'(?P<n>' + _CONDITION_NUMBER + r')\s*(?P<scale>억|만|천)?\s*(?P<unit>원|개월|년|%)(?![\d.,])')


def _declared_calculation_scopes(resolved, keys):
    scopes = set()
    for key in keys:
        item = draft_item(resolved, key)
        if not item:
            continue
        scope = calculation_scope(item)
        if scope:
            scopes.add(scope)
        elif item['kind'] == 'D':
            for metric in item['payload'].get('source_metrics', []):
                matches = [calculation_scope(v) for v in resolved.items.values()
                           if v['kind'] == 'M' and v['payload'] == metric]
                if len(matches) == 1 and matches[0]:
                    scopes.add(matches[0])
    return scopes


def _choose_input(resolved, keys, *, roles, fields=(), value, common=False):
    """Select an input only within the declared accepted calculation scope.

    Multiple matching branches require a proven common group. Multiple input
    roles/paths, even with the same value, never become an arbitrary match.
    """
    scopes = _declared_calculation_scopes(resolved, keys)
    if not scopes:
        return None
    catalog = input_catalog(resolved)
    shared_input_groups(resolved)
    eligible = []
    for key, item in catalog.items():
        c = item['context']
        if (calculation_scope(item) not in scopes or c['role'] not in roles
                or (fields and c.get('field') not in fields)
                or numeric(c.get('value')) != value):
            continue
        eligible.append(key)
    if len(scopes) == 1 and len(eligible) == 1 and not (common and len(resolved.scenarios) > 1):
        return eligible[0]
    if not common or not eligible:
        return None
    groups = {tuple(catalog[k]['context'].get('common_refs', ())) for k in eligible}
    if len(groups) != 1 or not next(iter(groups)):
        return None
    group = next(iter(groups))
    group_scopes = {calculation_scope(catalog[k]) for k in group}
    if not scopes <= group_scopes or not set(eligible) <= set(group):
        return None
    return next(k for k in group if k in eligible)


_MONTHLY_LITERAL = re.compile(r'(?<![\w])(?P<prefix>매달|매월|월말|월초)\s*(?P<timing>말|초)?\s*(?P<n>' + _CONDITION_NUMBER + r')\s*(?P<scale>억|만|천)?\s*원(?=\s*(?:씩|납입|저축|적립))')


def _matches_native_timing(resolved, key, expected):
    if expected is None:
        return True
    c = input_catalog(resolved)[key]['context']
    scope = calculation_scope(input_catalog(resolved)[key])
    for item in resolved.items.values():
        if calculation_scope(item) != scope:
            continue
        source = resolved.accepted.get(scope[0], {})
        evidence = (source.get('data') or {}).get('calculation_evidence') or {}
        record = evidence.get(item['payload'].get('evidence_ref')) if isinstance(evidence, dict) else None
        if (not isinstance(record, dict) or record.get('result_alias') != scope[2]
                or record.get('tool') != c.get('calculation_tool')):
            continue
        inputs = record.get('inputs')
        if not isinstance(inputs, dict):
            continue
        if c.get('position_kind'):
            positions = inputs.get(c['position_kind'])
            index = c.get('position_index')
            if not isinstance(positions, list) or type(index) is not int or not 0 <= index < len(positions):
                return False
            position = positions[index]
            inputs = position.get('terms') if isinstance(position, dict) else None
            if not isinstance(inputs, dict):
                return False
        timing = inputs.get('contribution_timing')
        return timing == expected or (expected == 'beginning' and timing in ('begin', 'start'))
    return False


def bind_native_input_literals(resolved, value, keys, *, title=False):
    """Convert exact typed *input* expressions, never raw financial results.

    The label determines field and unit before value matching. A plain number
    without an input role stays invalid. Cross-branch matching requires a
    common family with the same path/value and explicit collective language.
    """
    if not isinstance(value, str):
        return value, []
    common = common_claim(value)
    used = []
    scopes = _declared_calculation_scopes(resolved, keys)
    if not scopes:
        return value, []
    # Match the longest role label first; never reinterpret a suffix of
    # '기존 월 저축 납입액' or '신규 적금 계획 월 납입액' as a generic amount.
    labels = defaultdict(set)
    for field, (label, unit, role) in _FIELDS.items():
        if unit in ('KRW', 'month', '%') and role in ('money', 'rate', 'period', 'position_period', 'ratio'):
            labels[label].add(field)
    labels['기간'].update(('horizon_months', 'months', 'term_months'))
    labels['계산 기간'].update(('horizon_months', 'months', 'term_months'))
    labels['공통 기간'].update(('horizon_months', 'months', 'term_months'))
    label_pattern = re.compile(r'(?<![\w])(?P<label>' + '|'.join(re.escape(x) for x in sorted(labels, key=lambda x: (-len(x), x)))
                               + r')(?P<join>\s*(?:은|는|이|가|[:：=])?\s*)(?P<raw>' + _CONDITION_VALUE.pattern + r')')
    # A generic month expression must really be a time condition, not the
    # amount of a different result. Prefer the existing exact question phrase
    # binding for temporal wording when it is backed by the native period.
    def add(key):
        if key and key not in used:
            used.append(key)
        return '[[' + key + ':v]]'

    def labeled(match):
        if re.search(r'(?:예상|계산된|실제|확정|최대|필요)\s*$', match.string[:match.start()]):
            return match.group()
        if re.match(r'\s*(?:이상|이하|초과|미만|부터|까지|정도|대(?!출))', match.string[match.end():]):
            return match.group()
        fieldset = labels[match['label']]
        n = numeric(match['n'].replace(',', ''))
        if n is None:
            return match.group()
        unit = match['unit']
        if match['scale'] and unit != '원':
            return match.group()
        typed_unit = {'원': 'KRW', '개월': 'month', '년': 'month', '%': '%'}[unit]
        if unit == '원':
            n *= {None: 1, '천': 1000, '만': 10000, '억': 100000000}[match['scale']]
        elif unit == '년':
            n *= 12
        fields = tuple(f for f in fieldset if _FIELDS[f][1] == typed_unit)
        if not fields:
            return match.group()
        # Monetary labels may also name results. Insist on input framing,
        # never treat an asserted calculated monthly payment as a condition.
        if typed_unit in ('KRW', '%') and not (common or re.search(r'계산\s*입력|가정|조건|기준|납입할|납입하는', value)):
            return match.group()
        key = _choose_input(resolved, keys, roles=tuple({_FIELDS[f][2] for f in fields}), fields=fields, value=n, common=common)
        return match['label'] + match['join'] + add(key) if key else match.group()

    def monthly(match):
        # A contribution amount is an input only with an explicit cadence and
        # deposit/accumulation grammar. If month-end/start is said, check it
        # independently in every matched native calculation.
        n = numeric(match['n'].replace(',', ''))
        if n is None:
            return match.group()
        n *= {None: 1, '천': 1000, '만': 10000, '억': 100000000}[match['scale']]
        key = _choose_input(resolved, keys, roles=('money',),
                            fields=('monthly_contribution_krw', 'new_savings_monthly_contribution_krw'),
                            value=n, common=common)
        if not key:
            return match.group()
        timing = match['timing'] or {'월말': '말', '월초': '초'}.get(match['prefix'])
        expected = {'말': 'end', '초': 'beginning'}.get(timing)
        members = input_catalog(resolved)[key]['context'].get('common_refs', (key,)) if common else (key,)
        if not all(_matches_native_timing(resolved, member, expected) for member in members):
            return match.group()
        return match['prefix'] + ((' ' + match['timing']) if match['timing'] else '') + ' ' + add(key)

    def temporal(match):
        if not match['when'] and not title:
            return match.group()
        months = int(match['n']) * (12 if match['unit'] == '년' else 1)
        key = _choose_input(resolved, keys, roles=('period',), fields=('horizon_months', 'months', 'term_months'),
                            value=months, common=common)
        if not key:
            return match.group()
        return add(key) + (match['when'] or '')

    parts = re.split(r'(\[\[[^\[\]\n]*\]\])', value)
    for index in range(0, len(parts), 2):
        parts[index] = label_pattern.sub(labeled, parts[index])
        parts[index] = _MONTHLY_LITERAL.sub(monthly, parts[index])
        parts[index] = _PERIOD_LITERAL.sub(temporal, parts[index])
    return ''.join(parts), used


def input_refs_in_literal(resolved, value, keys=(), *, title=False):
    """Recover only explicitly framed input spans, never raw output amounts.

    This is a deliberately narrow lexical compatibility path for a model that
    copied a typed input instead of the I token. Unknown values and bare
    numerical coincidences remain invalid. Exact labels are only substituted
    in conditional/heading positions, not in asserted rates or results.
    """
    if not isinstance(value, str):
        return value, []
    candidates = []
    catalog = input_catalog(resolved)
    result_sids = {resolved.items[k]['payload'].get('scenario_id') for k in keys if k in resolved.items}
    for key, item in catalog.items():
        c = item['context']
        literal = c['literal']
        if c['role'] == 'scenario_label' and re.search(r'\d', literal):
            if result_sids and c['scenario_id'] not in result_sids:
                continue
            pattern = (r'(?<![\w\d.,])' + re.escape(literal)
                       + r'(?=\s*(?:[:：]|의\s*경우|인\s*경우|일\s*때|조건(?:에서|의|으로)?|기준|시나리오|전략|안(?:은|의|이|에서는)))')
            candidates.append((key, pattern))
            if c['scenario_id'] in result_sids:
                # A branch label used as the topic of a comparison clause.
                # Keep the leading separator outside the replacement.
                candidates.append((key, r'(?<![\w\d.,])' + re.escape(literal)
                                   + r'(?=\s*(?:은|는|이|가)\s)'))
        elif c['source'] == 'user_question' and c['role'] == 'age':
            # Self-reported age must remain a condition, never a product age limit.
            pattern = (r'(?<![\w\d.,])' + re.escape(literal)
                       + r'(?=\s*(?:이시|이신|시라면|이라면|라면|인\s*(?:점|경우|사용자|고객|분|상태)|라는\s*(?:점|조건)|이라고\s*(?:하셨|말씀)|이므로|이어서))')
            candidates.append((key, pattern))
            candidates.append((key, r'(?:현재|말씀하신|질문에서 제시한|사용자님은|사용자께서는|고객님은)\s+'
                               + re.escape(literal) + r'(?!\s*(?:이상|이하|미만|초과|부터|까지))'))
        elif c['source'] == 'user_question' and c['role'] == 'money':
            # A typed user quote can be shown for a search/recommendation even
            # when no Fund result exists. Require an explicit input frame;
            # never infer a result from a matching raw number.
            if re.search(r'(?:예상|계산된|실제|확정|최대|최소)\s*(?:월|납입|지원|상환|금액)', value):
                continue
            pattern = (r'(?<![\w\d.,])' + re.escape(literal)
                       + r'(?=\s*(?:을|를|으로|로|씩|의\s*(?:예산|조건)|기준|조건|가정|이내))')
            if re.search(r'질문|제시|말씀|예산|조건|기준|가정|추천|새\s*적금|신규\s*저축|나눠|배분', value):
                candidates.append((key, pattern))
        elif c['source'] == 'user_question' and c['role'] == 'period':
            # A duration needs an actual same-period verified calculation ref.
            if not any(period_ref(resolved, k) == key for k in keys):
                continue
            if literal.endswith(('뒤', '후', '동안', '간')):
                pattern = r'(?<![\w\d.,])' + re.escape(literal) + r'(?![\d.,])'
            else:
                pattern = (r'(?<![\w\d.,])' + re.escape(literal)
                           + r'(?=\s*(?:뒤|후|동안|간|기준|전망|의\s*예상))')
            candidates.append((key, pattern))
    # Prefer scenario-specific labels and longer exact phrases. Never substitute
    # inside already-formed tokens. Check all declarations again in builder.
    used = []
    parts = re.split(r'(\[\[[^\[\]\n]*\]\])', value)
    for i in range(0, len(parts), 2):
        part = parts[i]
        for key, pattern in candidates:
            part, count = re.subn(pattern, '[[' + key + ']]', part)
            if count and key not in used:
                used.append(key)
        parts[i] = part
    converted, native = bind_native_input_literals(resolved, ''.join(parts), keys, title=title)
    return converted, list(dict.fromkeys((*used, *native)))


_INPUT_AS_RESULT = re.compile(
    r'(?:실제\s*(?:적용금리|지급액|수령액|승인\s*한도)|확정\s*(?:금리|지원액|지급액|수령액)|'
    r'가입\s*(?:가능\s*연령|연령\s*제한)|(?:예상|계산된)\s*(?:수익|만기액|순자산|총자산))'
    r'\s*(?:(?:은|는|이|가)\s*|[:：=]\s*)?\[\[(I[0-9]{4})(?::v)?\]\]'
)


# Only direct input-result pairs; prose may explain a requested period and a
# different available calculation period without attaching one to the other.
_DIRECT_INPUT_RESULT = re.compile(
    r'\[\[(I[0-9]{4})(?::v)?\]\]\s*(?:(?:의\s*경우|인\s*경우|조건|기준|에서는|은|는)\s*)?'
    r'[:：·-]?\s*\[\[(M[0-9]{4})(?::v)?\]\]'
)


# Direct attribution only, not an arbitrary mention of the user's question.
_USER_SOURCE = (r'(?:질문(?:에서|에)\s*(?:직접\s*)?(?:제시|명시|입력|말씀)(?:한|하신|해\s*주신)|'
                r'말씀(?:\s*하신|\s*해\s*주신|하셨던)|(?:알려|말해|입력해)\s*주신|(?:사용자(?:님)?(?:가|께서)|고객(?:님)?(?:이|께서))\s*'
                r'(?:직접\s*)?(?:제시|제공|입력|설정|말씀)(?:한|하신|해\s*주신)|입력해\s*주신)')
_USER_ATTRIBUTION = re.compile(
    _USER_SOURCE + r'\s*(?:(?:[가-힣]+\s*){0,4}(?:은|는|이|가|[:：])?\s*)?'
    r'\[\[(I[0-9]{4})(?::v)?\]\]'
)
_USER_SUFFIX = re.compile(
    r'\[\[(I[0-9]{4})(?::v)?\]\]\s*(?:은|는|이|가|을|를|라고|이라고)?\s*'
    r'(?:질문(?:에서|에)|사용자(?:님)?(?:가|께서)|고객(?:님)?(?:이|께서))\s*(?:직접\s*)?'
    r'(?:제시|명시|제공|입력|설정|말씀)(?:하셨|했|한|하신)'
)


def repair_input_attribution(resolved, value):
    """Only correct explicit false user-source prefixes of declared I tokens.

    The normal scope/number/authority checks still run on the corrected text.
    No input or result is added, and no source is upgraded by value equality.
    """
    def replace(match):
        item = input_catalog(resolved).get(match.group(1))
        if not item or item['context']['source'] == 'user_question':
            return match.group()
        origin = '시나리오에 설정한' if item['context']['source'] == 'scenario' else '계산에 사용한'
        return re.sub(_USER_SOURCE, origin, match.group(), count=1)
    return _USER_ATTRIBUTION.sub(replace, value)


def validate_input_usage(resolved, value, *, field):
    """Reject explicit input-as-result, false provenance and scope mismatch."""
    for attribution in (*_USER_ATTRIBUTION.finditer(value), *_USER_SUFFIX.finditer(value)):
        item = input_catalog(resolved).get(attribution.group(1))
        if item and item['context']['source'] != 'user_question':
            raise AdviceContractError('INPUT_PROVENANCE_MISMATCH', details={
                'field': field, 'reason': 'input_source_is_not_user_question',
                'reference': attribution.group(1),
            })
    if len(resolved.scenarios) > 1:
        shared_input_groups(resolved)
        for match in re.finditer(r'\[\[(I[0-9]{4})(?::v)?\]\]', value):
            item = input_catalog(resolved).get(match.group(1))
            if not item or item['context']['source'] != 'calculation_input':
                continue
            prefix = re.split(r'[.!?。！？\n;]', value[:match.start()])[-1]
            # Do not treat a following branch-specific contrast as common.
            if (_collective_prefix(resolved, prefix)
                    and not item['context'].get('common_refs')):
                raise AdviceContractError('INPUT_SCOPE_MISMATCH', details={
                    'field': field, 'reason': 'input_not_verified_common', 'reference': match.group(1)})
    match = _INPUT_AS_RESULT.search(value)
    if match:
        raise AdviceContractError('INPUT_USED_AS_RESULT', details={
            'field': field, 'reason': 'input_reference_is_not_result_evidence',
            'reference': match.group(1),
        })
    for match in _DIRECT_INPUT_RESULT.finditer(value):
        condition = input_catalog(resolved).get(match.group(1))
        result = resolved.items.get(match.group(2))
        if not condition or not result:
            continue
        c, p = condition['context'], result['payload']
        wrong_branch = (c['scenario_id'] is not None and p.get('scenario_id') is not None
                        and c['scenario_id'] != p['scenario_id'])
        wrong_period = False
        if c['role'] == 'period' and c['value'] is not None:
            own = period_ref(resolved, match.group(2))
            own_condition = input_catalog(resolved).get(own)
            if own_condition:
                wrong_period = own_condition['context']['value'] != c['value']
        wrong_calculation = (c['source'] == 'calculation_input'
                             and (c.get('source_task_id'), c.get('source_run_id'), c.get('calculation_alias'))
                             != (p.get('source_task_id'), p.get('source_run_id'), result['internal'].get('alias')))
        if wrong_branch or wrong_calculation:
            # Only an explicit common assertion can refer to another member
            # of this *same* proven input group. Direct local attribution is
            # still checked against the original task/run/alias/branch.
            shared_input_groups(resolved)
            members = c.get('common_refs', ())
            prefix = re.split(r'[.!?。！？\n]', value[:match.start()])[-1]
            if members and _collective_prefix(resolved, prefix) and calculation_scope(result) in {
                    calculation_scope(input_catalog(resolved)[key]) for key in members}:
                wrong_branch = wrong_calculation = False
        if wrong_branch or wrong_period or wrong_calculation:
            raise AdviceContractError('INPUT_SCOPE_MISMATCH', details={
                'field': field, 'reason': 'input_branch_or_period_mismatch',
                'reference': match.group(1),
            })


def candidate_request_condition(resolved, visible_summary):
    """Short request-side budget cue; never a calculated result or approval.

    The template binding is authoritative. Ambiguous several monthly amounts
    or another kind of consultation are left to the normal answer.
    """
    templates = {e.get('template_id') for b in getattr(resolved, 'advice_hierarchy', {}).get('branches', [])
                 for e in b.get('evaluations', []) if e.get('binding') in ('direct_stage', 'explicit')}
    if resolved.scenarios or not templates.intersection(('saving_recommendation', 'maintain_and_add')):
        return '', []
    if not any(i['kind'] == 'C' and i['context'].get('agent') == 'product' for i in resolved.items.values()):
        return '', []
    monthly = [k for k, i in input_catalog(resolved).items() if i['context'].get('source') == 'user_question'
               and i['context'].get('field') == 'question_monthly_amount']
    if len(monthly) != 1 or monthly[0] in visible_summary:
        return '', []
    key = monthly[0]
    prefix = '기존 계약을 유지하려는 요청이며, ' if 'maintain_and_add' in templates else ''
    return prefix + '질문에서 제시한 [[' + key + ':v]]의 저축 예산에 맞는 납입 조건을 확인해야 합니다.', [key]
