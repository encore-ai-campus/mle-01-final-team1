"""Typed, request-local amounts, never a Fund result or approval evidence.

Use the existing won parser. No profile/intent value is promoted to a current
user statement. Ambiguous values and compound/multi-branch requests stay out
of the request-side subtraction path.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from agent.consultation.amounts import MONEY, complete_numeric_span, parse_money
from agent.consultation.clarification import derive_deposit, valid_fact


@dataclass(frozen=True)
class NamedAmount:
    field: str
    label: str
    amount_text: str
    quote: str
    value: int


# Native consultation field names, not evaluation-case IDs.
_LABELS = {
    'deposit_total_krw': ('보유 현금', r'보유\s*현금|전체\s*보유\s*자금|보유\s*자금|보유한\s*돈|현금'),
    'emergency_reserve_krw': ('비상금', r'비상\s*예비비|비상\s*자금|비상금'),
    'deposit_principal_krw': ('예치 예정 금액', r'예치할\s*(?:돈|금액)|예금할\s*(?:돈|금액)|예치\s*예정\s*금액'),
    'jeonse_deposit_krw': ('전세보증금', r'전세\s*보증금'),
    'own_funds_krw': ('자기자금', r'자기\s*(?:자금|돈)|전세에\s*(?:쓸|사용할)\s*(?:돈|자금)'),
}
_UNCERTAIN = re.compile(r'아니라|아닌데|말고|정정|혹은|또는|가정|만약|예를\s*들어|예시|친구|부모님|배우자|형제|타인|각각|기존안|전환안')
_NON_EXACT = re.compile(r'\s*(?:이상|이하|미만|초과|정도|가량|내외|부터|까지|[~～]|에서\s*\d)')
_PREFIX = {
    field: re.compile(r'(?<![가-힣\w])(?:' + alias + r')\s*(?:은|는|이|가|을|를|으로|로|[:：=])?\s*'
                      r'(?P<amount>' + MONEY + r')(?!\d)')
    for field, (_, alias) in _LABELS.items()
}
_SUFFIX = {
    'emergency_reserve_krw': re.compile(r'(?P<amount>' + MONEY + r')\s*(?:은|는|을|를)?\s*비상금(?:으로|은|이야|입니다|으로는)'),
}


def named_amounts(question: str) -> dict[str, NamedAmount]:
    """Exact labels and exact won quotes; conflicting values are not picked."""
    if not isinstance(question, str) or len(question) > 6000 or _UNCERTAIN.search(question):
        return {}
    from agent.profile.numeric_uncertainty import uncertain_spans
    uncertain = list(uncertain_spans(question))
    result = {}
    for field, (label, _) in _LABELS.items():
        matches = []
        ambiguous = False
        for pattern in (_PREFIX[field], _SUFFIX.get(field)):
            if pattern is None:
                continue
            for m in pattern.finditer(question):
                if _NON_EXACT.match(question[m.end():]):
                    ambiguous = True
                    continue
                # Do not interpret a negative number's positive suffix.
                if (not complete_numeric_span(question, *m.span('amount'))
                        or any(a < m.end('amount') and m.start('amount') < b for a, b, _ in uncertain)):
                    ambiguous = True
                    continue
                value = parse_money(m['amount'])
                if value is not None:
                    matches.append(NamedAmount(field, label, m['amount'], m.group(), value))
        if not ambiguous and matches and len({item.value for item in matches}) == 1:
            result[field] = matches[0]
    return result


@dataclass(frozen=True)
class RequestArithmetic:
    field: str
    label: str
    value: int
    operands: tuple[str, str]
    operation: str = 'subtract'


def request_arithmetic(question, facts, categories):
    """Only an explicitly scoped subtraction of two user-reported amounts.

    The deposit calculation reuses the native guided intake derivation. A
    housing shortfall is not a lending calculation: it omits fees, limits,
    credit, personal rates, and eligibility. No result metric is created.
    """
    # Never mix original and later clarification text to guess a new budget.
    # Conflicting facts stay unselected even before this check.
    if '\n추가 답변:' in question or _UNCERTAIN.search(question) or re.search(r'[-−]\s*\d', question):
        return None
    if categories == {'deposit'} and re.search(r'예금|예치', question) and re.search(r'빼고|제외|남겨|비상금으로|따로|별도', question) and not re.search(r'포함|전부|모두|합쳐', question):
        keys = ('deposit_total_krw', 'emergency_reserve_krw')
        if not all(k in facts for k in keys):
            return None
        native = {'guided_kind': 'deposit', 'facts': {
            k: {'value': item.value, 'quote': item.amount_text, 'source': 'user_reported'}
            for k, item in facts.items() if k in (*keys, 'deposit_principal_krw')}}
        # An explicit principal is independent input, not a derived claim.
        if 'deposit_principal_krw' in native['facts']:
            return None
        derive_deposit(native, None)
        item = native['facts'].get('deposit_principal_krw')
        if valid_fact('deposit_principal_krw', item, native['facts']):
            return RequestArithmetic('deposit_budget_krw', '예치에 사용할 수 있는 자금', item['value'], keys)
    elif categories == {'loan'} and re.search(r'전세', question) and re.search(r'대출', question):
        keys = ('jeonse_deposit_krw', 'own_funds_krw')
        if all(k in facts for k in keys):
            total, own = (facts[k].value for k in keys)
            if total >= own:
                return RequestArithmetic('jeonse_shortfall_krw', '보증금 기준 부족 자금', total - own, keys)
    return None


def augment_request_money(resolved, catalog, add):
    """Append new refs after existing I refs; never renumber a legacy reference."""
    if resolved.general or resolved.scenarios:
        return
    question = resolved.question or ''
    # No reinterpreting a prior-turn/profile amount as a new user assertion.
    if '\n추가 답변:' in question:
        return
    facts = named_amounts(question)
    if not facts:
        return
    fields = {}
    for field, fact in facts.items():
        matched = []
        for key, item in catalog.items():
            c = item['context']
            if c['source'] != 'user_question' or c['role'] != 'money':
                continue
            old = named_amounts(c['literal']).get(field)
            if old and old.value == fact.value:
                matched.append(key)
        key = matched[0] if len(matched) == 1 else None
        if not key:
            literal = fact.label + ' ' + fact.amount_text
            key = add('user_question', 'money', literal, '질문에서 제시한 ' + literal,
                      field=field, value=fact.value, label=fact.label)
        if key is None:
            continue
        c = catalog[key]['context']
        c.update(semantic_field=field, value=fact.value, label=fact.label, unit='KRW',
                 amount_text=fact.amount_text, source_quote=fact.quote)
        fields[field] = key
    candidates = [item for item in resolved.items.values() if item['kind'] == 'C']
    # A mixed request or accepted Fund result is not a local subtraction case.
    if not candidates or any(i['context'].get('agent') != 'product' for i in candidates):
        return
    if any(i['kind'] == 'M' and not i['payload'].get('candidate_id') for i in resolved.items.values()):
        return
    categories = {i['context'].get('category') for i in candidates}
    derived = request_arithmetic(question, facts, categories)
    if not derived or not all(k in fields for k in derived.operands):
        return
    amount = f'{derived.value:,}원'
    literal = derived.label + ' ' + amount
    key = add('request_arithmetic', 'request_budget', literal,
              literal + ' (질문 금액의 단순 차액)', field=derived.field,
              value=derived.value, label=derived.label)
    if key:
        catalog[key]['context'].update(unit='KRW', amount_text=amount,
                                      operation=derived.operation,
                                      derived_from=[fields[k] for k in derived.operands])


def budget_cue(catalog, visible_summary):
    """Server-owned answer lead, never a metric or an approval assertion."""
    budgets = [(key, item['context']) for key, item in catalog.items()
               if item['context']['source'] == 'request_arithmetic']
    if len(budgets) != 1:
        return '', []
    key, c = budgets[0]
    if key in visible_summary:
        return '', []
    left, right = c['derived_from']
    if c['field'] == 'deposit_budget_krw':
        tail = '입니다.'
    else:
        tail = '입니다. 실제 대출 가능 금액이나 승인 한도는 별도 확인이 필요합니다.'
    return ('질문에서 제시한 [[' + left + ':v]]에서 [[' + right + ':v]]을 빼면 '
            '[[' + key + ']]' + tail), [left, right, key]


# Only a direct, affirmative loan/approval/result label attached to a request
# budget is rejected here. A separate sentence explaining the actual limit is
# unknown, or a user's budget/desired amount, is still allowed.
_RESULT_LABEL = re.compile(
    r'(?:실제\s*(?:대출\s*)?(?:가능\s*금액|한도|승인액|승인\s*금액|지급액)|'
    r'(?:대출\s*)?승인\s*(?:한도|금액)|대출\s*(?:가능\s*금액|한도)|'
    r'(?:확정|실제|예상)\s*(?:이자|수익|만기액))'
    r'\s*(?:(?:은|는|이|가)\s*|[:：=]\s*)?\[\[(I[0-9]{4})(?::v)?\]\]'
)


def mislabeled_budget(value, catalog):
    for match in _RESULT_LABEL.finditer(value):
        if catalog.get(match.group(1), {}).get('context', {}).get('source') == 'request_arithmetic':
            return match.group(1)
    return None
