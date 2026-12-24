"""Small, typed projection of accepted calculation inputs, never raw state.

The path is relative to calculation_evidence.inputs. Position identity is the
native collection/index in that specific calculation, not a product-name guess.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re


@dataclass(frozen=True)
class InputValue:
    field: str
    path: tuple
    value: object
    position_kind: str | None = None
    position_index: int | None = None
    multiple: bool = False


# Public labels for numeric/enum fields. Canonical nested names deliberately
# differ from existing monthly obligations, even when values happen to match.
EXTRA_FIELDS = {
    'monthly_budget_krw': ('월 배정 예산', 'KRW', 'money'),
    'monthly_net_income_krw': ('월 실수령 소득', 'KRW', 'money'),
    'monthly_living_expenses_krw': ('월 생활비', 'KRW', 'money'),
    'monthly_debt_payment_krw': ('기존 월 의무상환액', 'KRW', 'money'),
    'total_assets_krw': ('시작 총자산', 'KRW', 'money'),
    'available_assets_krw': ('시작 가용자산', 'KRW', 'money'),
    'total_debt_krw': ('시작 부채', 'KRW', 'money'),
    'confirmed_refund_krw': ('입력 정산액', 'KRW', 'money'),
    'fees_krw': ('수수료', 'KRW', 'money'),
    'clawback_krw': ('환수액', 'KRW', 'money'),
    'deposit_krw': ('보증금', 'KRW', 'money'),
    'available_cash_krw': ('시작 가용 현금', 'KRW', 'money'),
    'monthly_rent_krw': ('월세', 'KRW', 'money'),
    'loan_balance_krw': ('대출 잔액', 'KRW', 'money'),
    'initial_goal_assets_krw': ('초기 목표자금', 'KRW', 'money'),
    'savings_share_pct': ('여유예산 저축 배분 비율', '%', 'ratio'),
    'elapsed_months': ('이미 납입한 기간', 'month', 'period'),
    'extra_repayment_fee_krw': ('추가상환 수수료', 'KRW', 'money'),
}

# Only explicit native collection/term fields. Do not recursively flatten
# arbitrary maps, schedules, benefits, metadata, or user/profile contents.
_NESTED = {
    'savings': ('신규 적금 계획', 'new_savings', {
        'monthly_contribution_krw': ('월 납입액', 'KRW', 'money'),
        'annual_rate_pct': ('연 금리', '%', 'rate'),
        'term_months': ('가입 기간', 'month', 'position_period'),
        'contribution_timing': ('납입 시점', 'timing', 'convention'),
        'interest_type': ('이자 방식', 'interest_type', 'convention'),
        'tax_rate_pct': ('세율', '%', 'rate'),
    }),
    'deposits': ('신규 예금 계획', 'new_deposit', {
        'principal_krw': ('원금', 'KRW', 'money'),
        'annual_rate_pct': ('연 금리', '%', 'rate'),
        'term_months': ('가입 기간', 'month', 'position_period'),
        'interest_type': ('이자 방식', 'interest_type', 'convention'),
        'tax_rate_pct': ('세율', '%', 'rate'),
    }),
    'loans': ('신규 대출 계획', 'new_loan', {
        'principal_krw': ('원금', 'KRW', 'money'),
        'annual_rate_pct': ('연 금리', '%', 'rate'),
        'term_months': ('상환 기간', 'month', 'position_period'),
        'repayment_method': ('상환 방식', 'repayment_method', 'convention'),
        'fees_krw': ('수수료', 'KRW', 'money'),
        'rate_kind': ('금리 유형', 'rate_kind', 'convention'),
    }),
}
ENUM_LABELS = {
    'timing': {'beginning': '월초', 'begin': '월초', 'start': '월초', 'end': '월말'},
    'interest_type': {'simple': '단리', 'compound': '복리'},
    'repayment_method': {'equal_principal': '원금균등 상환', 'equal_payment': '원리금균등 상환', 'bullet': '만기일시상환'},
    'rate_kind': {'fixed': '고정금리', 'variable_assumed': '변동금리 가정'},
}
NESTED_FIELDS = {
    prefix + '_' + field: (label + ' ' + spec[0], spec[1], spec[2])
    for label, prefix, fields in _NESTED.values() for field, spec in fields.items()
}


def numeric(value):
    if type(value) not in (int, float, str):
        return None
    if isinstance(value, str) and not re.fullmatch(r'-?\d{1,16}(?:\.\d{1,12})?', value):
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() and abs(d) <= Decimal('1000000000000000') else None


def typed_value(value, unit):
    """Validate type and range; do not treat a null or boolean as zero."""
    if unit in ENUM_LABELS:
        return ENUM_LABELS[unit].get(value) if isinstance(value, str) else None
    d = numeric(value)
    if d is None:
        return None
    if unit == 'month' and (d != d.to_integral_value() or not 0 < d <= 1200):
        return None
    if unit == '%' and abs(d) > 1000:
        return None
    if unit not in ('KRW', 'month', '%'):
        return None
    return d


def format_value(value, unit):
    d = typed_value(value, unit)
    if d is None:
        return None
    if isinstance(d, str):
        return d
    shown = f'{d:,.0f}' if d == d.to_integral_value() else format(d.normalize(), ',f')
    return shown + {'KRW': '원', 'month': '개월', '%': '%'}[unit]


def path_text(path):
    return ''.join(f'[{p}]' if isinstance(p, int) else ('.' if i else '') + p
                   for i, p in enumerate(path))


def iter_fields(tool, inputs, fields):
    """Ordered per-calculation selection: horizon, position terms, then flat.

    Each nested path is explicitly whitelisted and only available for the
    projection tool. Interleave positions by field (amounts before details).
    """
    if not isinstance(inputs, dict):
        return
    period_fields = ('horizon_months', 'months', 'term_months', 'target_period_months', 'after_term_months', 'loan_term_months')
    for name in period_fields:
        if name in fields and typed_value(inputs.get(name), fields[name][1]) is not None:
            yield InputValue(name, (name,), inputs[name])
    if tool == 'project_future_assets':
        for collection, (_, prefix, specs) in _NESTED.items():
            positions = inputs.get(collection)
            if not isinstance(positions, list):
                continue
            positions = positions[:20]  # native schema bound
            for name, spec in specs.items():
                for index, position in enumerate(positions):
                    terms = position.get('terms') if isinstance(position, dict) else None
                    if not isinstance(terms, dict) or typed_value(terms.get(name), spec[1]) is None:
                        continue
                    yield InputValue(prefix + '_' + name, (collection, index, 'terms', name), terms[name],
                                     collection, index, len(positions) > 1)
    for name, spec in fields.items():
        if name in period_fields or name in NESTED_FIELDS:
            continue
        if typed_value(inputs.get(name), spec[1]) is not None:
            yield InputValue(name, (name,), inputs[name])


def label_for_input(field, fields, *, position_kind=None, position_index=None, multiple=False):
    if multiple and position_kind in _NESTED and type(position_index) is int:
        label, prefix, specs = _NESTED[position_kind]
        name = field.removeprefix(prefix + '_')
        if name in specs:
            return f'{label} {position_index + 1}번 {specs[name][0]}'
    return fields[field][0]


def fair_fields(records, fields):
    """Bounded round-robin, so a large first strategy cannot starve another."""
    from collections import deque
    active = deque((scope, iter(iter_fields(tool, inputs, fields))) for scope, tool, inputs in records)
    while active:
        scope, stream = active.popleft()
        item = next(stream, None)
        if item is not None:
            yield scope, item
            active.append((scope, stream))
