"""Korean names and choices of consultation inputs, for every place that asks.

One lookup serves the graph's follow-up questions, the API form and the
resolver, so an internal field key is never the visible name of an input.
"""
from __future__ import annotations

from functools import lru_cache
import re

# Names that several templates word differently, or that only an Agent asks for.
LABELS = {
    'annual_rate_pct': '현재 계약의 약정금리(연 %)', 'principal_krw': '원금',
    'balance_krw': '현재 잔액', 'original_principal_krw': '최초 계약 원금', 'monthly_payment_krw': '월 상환액',
    'remaining_months': '남은 계약 기간', 'elapsed_months': '이미 경과한 기간', 'horizon_months': '비교할 평가 기간',
    'target_amount_krw': '목표 금액', 'monthly_budget_krw': '월 저축 예산', 'initial_goal_assets_krw': '현재 목표 자금',
    'contribution_timing': '납입 시점(월초/월말)', 'contract_name': '기존 계약 상품명',
    'calculation_amount_krw': '계산할 월 납입액 또는 일시 예치금',
    'prepayment_krw': '조기상환할 금액', 'prepayment_fee_krw': '조기상환 수수료',
    'after_term_months': '조기상환 뒤 남는 상환 기간',
    'repayment_method': '대출 상환 방식', 'rate_kind': '대출 금리 방식',
    'financial_profile.monthly_net_income_krw': '월 실수령액',
    'financial_profile.annual_gross_income_krw': '세전 연 소득',
    'financial_profile.monthly_living_expenses_krw': '월 생활비',
    'financial_profile.reported_monthly_savings_capacity_krw': '월 저축 가능액',
    'financial_profile.total_assets_krw': '총자산',
    'financial_profile.available_assets_krw': '지금 사용할 수 있는 자산',
    'financial_profile.total_debt_krw': '총부채',
    'financial_profile.monthly_debt_payment_krw': '월 부채 상환액',
    'financial_profile.holdings': '보유 금융상품', 'financial_profile.liabilities': '보유 대출',
    'financial_profile.policy_benefits': '이용 중인 지원 정책',
    'basic_profile.age': '나이', 'basic_profile.birth_date': '생년월일',
    'basic_profile.region_sido': '거주 시·도', 'basic_profile.region_sigungu': '거주 시·군·구',
    'basic_profile.employment_status': '취업 상태', 'basic_profile.has_regular_income': '정기 소득 여부',
    'basic_profile.household_size': '본인을 포함한 가구원 수', 'basic_profile.owns_home': '본인 명의 주택 보유 여부',
    'basic_profile.marital_status': '혼인 상태', 'basic_profile.risk_tolerance': '감수할 수 있는 금융 위험',
    'basic_profile.goals': '금융 목표',
}
# Inputs with a fixed set of values: tool code, visible name, how users say it.
CHOICES = {
    'repayment_method': (('equal_payment', '원리금균등상환', r'원리금\s*균등'),
                         ('equal_principal', '원금균등상환', r'원금\s*균등'),
                         ('bullet', '만기일시상환', r'만기\s*일시|일시\s*상환')),
    'rate_kind': (('fixed', '고정금리', r'고정'), ('variable_assumed', '변동금리', r'변동')),
    'contribution_timing': (('beginning', '월초', r'월\s*초'), ('end', '월말', r'월\s*말')),
}


@lru_cache(maxsize=None)
def _template_labels():
    """The only label the registered templates give a field."""
    from agent.supervisor.planning.tasks.registry import REGISTRY
    found = {}
    for template in REGISTRY.values():
        for row in template.requirements:
            found.setdefault(row.field, set()).add(row.label)
    return {field: next(iter(labels)) for field, labels in found.items() if len(labels) == 1}


def label_for(field):
    """A visible name, or the key itself when nobody has named the field."""
    label = LABELS.get(field) or LABELS.get('financial_profile.' + field) or LABELS.get('basic_profile.' + field)
    if label is None:
        # The form already appends the unit of a period or an amount.
        label = re.sub(r'\((?:개월|원)\)$', '', _template_labels().get(field, field))
    return label


def choice_code(field, value):
    """The one registered code that a value or a short reply names, else None."""
    if not isinstance(value, str):
        return None
    options = CHOICES.get(field, ())
    if re.search(r'아니|않|말고|모르|몰라', value):
        return None
    if value.strip() in {code for code, _, _ in options}:
        return value.strip()
    named = [code for code, _, pattern in options if re.search(pattern, value)]
    return named[0] if len(named) == 1 else None
