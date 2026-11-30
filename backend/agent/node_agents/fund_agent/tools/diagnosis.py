"""금융 프로필의 대표값 기반 진단 및 단순 원금 계산."""
from __future__ import annotations
from decimal import Decimal as D
from ..runtime.core import Input, Money, Months, fund_tool, Blocked, won


class PrincipalInput(Input):
    monthly_contribution_krw: Money
    months: Months


@fund_tool('diagnosis')
def calculate_principal(data: PrincipalInput) -> dict:
    """매월 일정 금액을 모을 때 이자 제외 총 납입 원금을 계산한다. 프로필 불필요."""
    return {'principal_krw': data.monthly_contribution_krw * data.months,
            'months': data.months, 'assumptions': ['이자 미반영']}


class CashflowInput(Input):
    monthly_net_income_krw: Money
    monthly_living_expenses_krw: Money
    monthly_debt_payment_krw: Money
    additional_monthly_income_krw: Money = 0
    additional_monthly_expense_krw: Money = 0
    new_monthly_debt_payment_krw: Money = 0
    monthly_cash_support_krw: Money = 0


@fund_tool('diagnosis')
def calculate_cashflow(data: CashflowInput) -> dict:
    """월소득에서 생활비와 기존 부채 상환을 차감하고, 명시적으로 추가한 월세·신규 대출·현금 지원을 반영한다. 추가 항목의 기본 0은 미확인 기존 항목을 대신하지 않는다."""
    base = data.monthly_net_income_krw - data.monthly_living_expenses_krw - data.monthly_debt_payment_krw
    return {'base_monthly_surplus_krw': base,
            'monthly_surplus_krw': base + data.additional_monthly_income_krw - data.additional_monthly_expense_krw - data.new_monthly_debt_payment_krw + data.monthly_cash_support_krw}


class NetWorthInput(Input):
    total_assets_krw: Money
    total_debt_krw: Money


@fund_tool('diagnosis')
def calculate_net_worth(data: NetWorthInput) -> dict:
    """총자산에서 총부채를 차감한다. 보유 상품과 개별 부채를 대표값에 다시 더하지 않는다."""
    return {'total_assets_krw': data.total_assets_krw, 'total_debt_krw': data.total_debt_krw,
            'net_worth_krw': data.total_assets_krw - data.total_debt_krw}


class SavingsCapacityInput(CashflowInput):
    existing_monthly_contribution_krw: Money
    monthly_reserve_krw: Money = 0


@fund_tool('diagnosis')
def calculate_savings_capacity(data: SavingsCapacityInput) -> dict:
    """확인된 기존 저축 납입 및 별도 예비비를 차감한 신규 저축 여력을 계산한다. 기존 납입 미확인은 0이 아니다."""
    c = calculate_cashflow({k: v for k, v in data.model_dump().items() if k in CashflowInput.model_fields})
    remaining = c['monthly_surplus_krw'] - data.existing_monthly_contribution_krw - data.monthly_reserve_krw
    return {**c, 'new_savings_capacity_krw': max(0, remaining), 'monthly_shortfall_krw': max(0, -remaining)}


class DebtBurdenInput(Input):
    monthly_net_income_krw: Money
    monthly_debt_payment_krw: Money


@fund_tool('diagnosis')
def calculate_debt_burden(data: DebtBurdenInput) -> dict:
    """세후 월소득 대비 월 원리금 부담률. 규제 DSR이 아니며 소득이 0이면 비율은 정의되지 않는다."""
    if data.monthly_net_income_krw == 0:
        return {'debt_burden_pct': None, 'warnings': ['월소득이 0원이므로 부담률을 계산할 수 없습니다.']}
    return {'debt_burden_pct': D(data.monthly_debt_payment_krw) * 100 / data.monthly_net_income_krw}


class FundingGapInput(Input):
    target_amount_krw: Money
    available_assets_krw: Money
    additional_initial_cost_krw: Money = 0
    usable_initial_support_krw: Money = 0


@fund_tool('diagnosis')
def calculate_funding_gap(data: FundingGapInput) -> dict:
    """초기 필요 금액에서 실제 사용 가능한 초기 자금 및 해당 용도의 지원금을 차감한다. 대출금은 소득/지원금으로 합산하지 않는다."""
    required = data.target_amount_krw + data.additional_initial_cost_krw
    return {'required_funding_krw': required,
            'funding_gap_krw': max(0, required - data.available_assets_krw - data.usable_initial_support_krw),
            'remaining_available_assets_krw': max(0, data.available_assets_krw - max(0, required - data.usable_initial_support_krw)),
            'unused_support_krw': max(0, data.usable_initial_support_krw-required)}
