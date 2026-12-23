"""Presentation of native, already accepted calculation relations.

No financial calculation is performed here. A relation is enabled only by the
native tool identity, its accepted evidence and unique approved output roles.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re


@dataclass(frozen=True)
class Relation:
    tool: str
    names: tuple[str, ...]
    input_names: tuple[str, ...]
    sentence: str


DEPOSIT = Relation(
    'calculate_deposit_allocation',
    ('deposit_total_krw', 'emergency_reserve_krw', 'principal_krw'),
    ('deposit_total_krw', 'emergency_reserve_krw'),
    '보유 현금 [[{0}:v]]에서 비상금 [[{1}:v]]을 제외하면 예금 가능 원금은 [[{2}:v]]입니다.',
)
RELATIONS = {DEPOSIT.tool: DEPOSIT}
CODE_PREFIX = 'native_relation:'


def _scope(item):
    p = item['payload']
    return (p.get('source_task_id'), p.get('source_run_id'),
            item['internal'].get('alias'), p.get('scenario_id'))


def _decimal(value):
    if type(value) not in (int, float, str):
        return None
    try:
        out = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return out if out.is_finite() else None


def relation_for_scope(resolved, scope, tool):
    """Return (spec, ordered keys) only for one accepted native calculation."""
    spec = RELATIONS.get(tool)
    if spec is None or not scope or not all(scope[:3]):
        return None
    # The existing common-result compiler can split/merge scenario clauses.
    # Keep this first relation registry to unambiguous single-calculation
    # consultations until cross-scenario relation contracts are supported.
    if scope[3] is not None or resolved.scenarios:
        return None
    by_name = {name: [] for name in spec.names}
    for key, item in resolved.items.items():
        if item['kind'] != 'M' or _scope(item) != scope or item['internal'].get('tool') != tool:
            continue
        p = item['payload']
        if p.get('name') in by_name:
            by_name[p['name']].append(key)
    if any(len(keys) != 1 for keys in by_name.values()):
        return None
    keys = tuple(by_name[name][0] for name in spec.names)
    items = [resolved.items[k] for k in keys]
    payloads = [i['payload'] for i in items]
    if any(p.get('unit') != 'KRW' or p.get('candidate_id') or p.get('feasible') is False
           or _decimal(p.get('value')) is None for p in payloads):
        return None
    refs = {p.get('evidence_ref') for p in payloads}
    if len(refs) != 1 or not next(iter(refs)):
        return None
    tid, run, alias, sid = scope
    out = resolved.accepted.get(tid, {})
    if out.get('run_id') != run or out.get('scenario_id') != sid:
        return None
    data = out.get('data') or {}
    evidence = data.get('calculation_evidence') or {}
    record = evidence.get(next(iter(refs))) if isinstance(evidence, dict) else None
    if not isinstance(record, dict) or record.get('tool') != tool or record.get('result_alias') != alias:
        return None
    inputs = record.get('inputs')
    if not isinstance(inputs, dict):
        return None
    # Check the input roles against the approved output echoes. Do not derive
    # the principal, repeat arithmetic, or replace the Fund result.
    if any(_decimal(inputs.get(name)) != _decimal(payloads[spec.names.index(name)]['value'])
           for name in spec.input_names):
        return None
    return spec, keys


def relation_for_keys(resolved, keys):
    """A declared metric must anchor one and only one native calculation."""
    items = [resolved.items[k] for k in dict.fromkeys(keys) if k in resolved.items]
    if not items or any(i['kind'] != 'M' or i['payload'].get('candidate_id') for i in items):
        return None
    scopes = {_scope(item) for item in items}
    tools = {item['internal'].get('tool') for item in items}
    if len(scopes) != 1 or len(tools) != 1:
        return None
    return relation_for_scope(resolved, next(iter(scopes)), next(iter(tools)))


# Closed grammar for the native subtraction relation. Only exact full
# sentences, exact operand roles and positive asserted results qualify.
_NUM = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?'
_AMOUNT = r'(?:' + _NUM + r'\s*(?:억|만|천)?\s*원|\[\[M[0-9]{4}(?::v)?\]\])'
_TOTAL = r'(?:보유\s*)?(?:현금|자금)|전체\s*(?:현금|자금)|총\s*(?:현금|자금)'
_RESERVE = r'(?:남겨\s*둘\s*)?비상\s*(?:금|자금)'
_PRINCIPAL = r'(?:예금|예치)(?:에\s*사용할\s*수\s*있는|할\s*수\s*있는|\s*가능한?)?\s*(?:원금|금액|자금)'
_OPERATOR = r'(?:제외하면|차감하면|빼면|남기면|남겨\s*두면|제외한\s*경우|차감한\s*경우)'
_RELATION_LITERAL = re.compile(
    r'\s*(?:[-•]\s*)?(?:(?:현재|질문에서\s*제시한|말씀하신)\s*)?'
    r'(?:' + _TOTAL + r')\s*(?P<total>' + _AMOUNT + r')\s*(?:에서|중)\s*'
    r'(?:' + _RESERVE + r')\s*(?P<reserve>' + _AMOUNT + r')\s*(?:을|를)\s*' + _OPERATOR + r'\s*,?\s*'
    r'(?:' + _PRINCIPAL + r')\s*(?:은|는|이|가|[:：=])?\s*(?P<principal>' + _AMOUNT + r')\s*'
    r'(?:입니다|이에요|예요|으로\s*계산됩니다|로\s*계산됩니다)[.。]?\s*'
)
_RELATION_TRAILING_RESULT = re.compile(
    r'\s*(?:[-•]\s*)?(?:(?:현재|말씀하신)\s*)?'
    r'(?:' + _TOTAL + r')\s*(?P<total>' + _AMOUNT + r')\s*(?:에서|중)\s*'
    r'(?:' + _RESERVE + r')\s*(?P<reserve>' + _AMOUNT + r')\s*(?:을|를)\s*' + _OPERATOR + r'\s*,?\s*'
    r'(?P<principal>' + _AMOUNT + r')\s*(?:까지|을|를)\s*(?:예금|예치)할\s*수\s*있습니다[.。]?\s*'
)
_MONEY = re.compile(r'(?P<n>' + _NUM + r')\s*(?P<scale>억|만|천)?\s*원')
_TOKEN = re.compile(r'\[\[(M[0-9]{4})(?::v)?\]\]')


def _matches_value(raw, key, resolved):
    token = _TOKEN.fullmatch(raw)
    if token:
        return token[1] == key
    amount = _MONEY.fullmatch(raw)
    if not amount:
        return False
    n = _decimal(amount['n'].replace(',', ''))
    # Unit normalization, not a financial calculation.
    scale = {None: 1, '천': 1000, '만': 10000, '억': 100000000}[amount['scale']]
    return n is not None and n * scale == _decimal(resolved.items[key]['payload']['value'])


def bind_native_relation_literals(resolved, value, declared):
    """Bind a complete role-specific relation, not a number search/replace."""
    if not isinstance(value, str) or len(value) > 1200:
        return value, []
    if any(key not in declared for key in _TOKEN.findall(value)):
        return value, []
    relation = relation_for_keys(resolved, declared)
    if not relation:
        return value, []
    spec, keys = relation
    if spec != DEPOSIT:
        return value, []
    match = _RELATION_LITERAL.fullmatch(value) or _RELATION_TRAILING_RESULT.fullmatch(value)
    if not match or not all(_matches_value(match[role], key, resolved)
                            for role, key in zip(('total', 'reserve', 'principal'), keys)):
        return value, []
    return spec.sentence.format(*keys), list(keys)


# A validated M token already carries its native label. Optional explicit
# role nouns here are checked against the same ordered relation, not inferred.
_TOKEN_AMOUNT = r'\[\[M[0-9]{4}(?::v)?\]\]'
_TOKEN_RELATION = re.compile(
    r'\s*(?:[-•]\s*)?(?:(?:현재|말씀하신|질문에서\s*제시한)\s*)?'
    r'(?:(?:' + _TOTAL + r')\s*)?(?P<total>' + _TOKEN_AMOUNT + r')\s*(?:에서|중)\s*'
    r'(?:(?:' + _RESERVE + r')\s*)?(?P<reserve>' + _TOKEN_AMOUNT + r')\s*(?:을|를)\s*' + _OPERATOR + r'\s*,?\s*'
    r'(?:(?:' + _PRINCIPAL + r')\s*(?:은|는|이|가|[:：=])?\s*)?(?P<principal>' + _TOKEN_AMOUNT + r')\s*'
    r'(?:입니다|이에요|예요|으로\s*계산됩니다|로\s*계산됩니다|(?:까지|을|를)\s*(?:예금|예치)할\s*수\s*있습니다)[.。]?\s*'
)


def relation_delivered(code, text, refs, required):
    """Check positive relation wording and the three ordered semantic roles.

    Raw text, rather than a label-only projection, is used so a swapped token
    cannot satisfy this rule simply by having all three references present.
    """
    if code != CODE_PREFIX + DEPOSIT.tool or len(required) != 3 or not set(required) <= set(refs):
        return False
    match = (_RELATION_LITERAL.fullmatch(text.strip()) or _RELATION_TRAILING_RESULT.fullmatch(text.strip())
             or _TOKEN_RELATION.fullmatch(text.strip()))
    if not match:
        return False
    return all((m := _TOKEN.fullmatch(match[role])) is not None and m[1] == key
               for role, key in zip(('total', 'reserve', 'principal'), required))
