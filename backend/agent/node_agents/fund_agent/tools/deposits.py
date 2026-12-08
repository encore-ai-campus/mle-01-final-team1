"""예금·적금 정방향 계산, 단리/복리, 세후 계산, 명시적 해지 환급액."""
from __future__ import annotations
from decimal import Decimal as D
from typing import Literal
from ..runtime.core import Input, Money, Months, Rate, Compounds, Blocked, fund_tool, pct, won


class DepositInput(Input):
    STATED_AS = {'principal_krw': 'deposit_principal_krw'}
    principal_krw: Money
    annual_rate_pct: Rate
    term_months: Months
    interest_type: Literal['simple', 'compound']
    compounds_per_year: Compounds | None = None
    tax_rate_pct: Rate | None = None


def deposit_exact(data: DepositInput) -> D:
    p, r, n = D(data.principal_krw), pct(data.annual_rate_pct), data.term_months
    if data.interest_type == 'simple':
        return p * (1 + r * n / 12)
    f = data.compounds_per_year
    if f is None:
        raise Blocked(['compounds_per_year'], '복리 주기가 필요합니다.')
    if n * f % 12:
        raise Blocked(['term_months', 'compounds_per_year'], '복리 주기와 기간이 일치하지 않습니다. 부분 기간 계산 규칙이 필요합니다.')
    return p * (1 + r / f) ** (n * f // 12)


def maturity_result(principal: int, gross: D, tax: D | None) -> dict:
    # 원 단위 예상 이자 반올림 후 세금도 원 단위 반올림. 실제 은행의 절사 규칙과 다를 수 있다.
    interest = won(gross - principal)
    withheld = None if tax is None else won(D(interest) * pct(tax))
    return {'principal_krw': principal, 'gross_interest_krw': interest,
            'gross_maturity_krw': principal + interest,
            'tax_krw': withheld, 'net_interest_krw': None if withheld is None else interest - withheld,
            'net_maturity_krw': None if withheld is None else principal + interest - withheld,
            'warnings': ['세율 미확인: 세전 수익만 산출'] if tax is None else [],
            'assumptions': ['명목 연이율, 기간 말 정산, 원 단위 반올림(실제 은행 약정과 다를 수 있음)']}


@fund_tool('deposit_savings')
def calculate_deposit_maturity(data: DepositInput) -> dict:
    """일시 예치 정기예금 만기 금액. 단리 또는 명목 연이율 복리(복리 주기 명시); 세율이 없으면 세전만 반환."""
    return maturity_result(data.principal_krw, deposit_exact(data), data.tax_rate_pct)


class SavingsInput(Input):
    monthly_contribution_krw: Money
    annual_rate_pct: Rate
    term_months: Months
    interest_type: Literal['simple', 'compound']
    contribution_timing: Literal['beginning', 'end']
    compounds_per_year: Compounds | None = None
    tax_rate_pct: Rate | None = None


def savings_exact(data: SavingsInput) -> D:
    m, i, n = D(data.monthly_contribution_krw), pct(data.annual_rate_pct) / 12, data.term_months
    beginning = data.contribution_timing == 'beginning'
    if data.interest_type == 'simple':
        return m * n + m * i * n * (n + (1 if beginning else -1)) / 2
    if data.compounds_per_year != 12:
        raise Blocked(['compounds_per_year'], '월 적립 복리 계산은 월복리만 지원합니다. 다른 복리 규칙은 별도 확인이 필요합니다.')
    if i == 0:
        return m * n
    factor = ((1 + i) ** n - 1) / i
    return m * factor * ((1 + i) if beginning else 1)


@fund_tool('deposit_savings')
def calculate_savings_maturity(data: SavingsInput) -> dict:
    """매월 같은 금액을 납입하는 적금. 납입 시점(월초/월말) 및 단리/월복리 구분. 세율 미확인은 세전만 계산."""
    return maturity_result(data.monthly_contribution_krw * data.term_months,
                           savings_exact(data), data.tax_rate_pct)


class TerminationInput(Input):
    principal_krw: Money
    confirmed_refund_krw: Money
    fees_krw: Money
    clawback_krw: Money


@fund_tool('deposit_savings')
def calculate_early_termination(data: TerminationInput) -> dict:
    """검증된 해지 정산금(수수료·환수 전)에서 별도 비용을 차감한다. 원금·기존 약정금리로 임의 해지 이율을 추측하지 않는다."""
    refund = data.confirmed_refund_krw - data.fees_krw - data.clawback_krw
    if refund < 0:
        raise Blocked(['confirmed_refund_krw', 'fees_krw', 'clawback_krw'], '해지 정산액과 비용의 기준 또는 추가 납부 여부를 확인해야 합니다.')
    return {'refund_krw': refund, 'net_gain_or_loss_krw': refund - data.principal_krw}
