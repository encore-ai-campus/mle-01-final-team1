"""원리금균등·원금균등·만기일시 상환 스케줄 및 조기상환 효과."""
from __future__ import annotations
from decimal import Decimal as D
from typing import Literal
from ..runtime.core import Input, Money, PositiveMoney, Months, Rate, Blocked, fund_tool, pct, won

Method = Literal['equal_payment', 'equal_principal', 'bullet']


class LoanInput(Input):
    principal_krw: PositiveMoney
    annual_rate_pct: Rate
    term_months: Months
    repayment_method: Method
    fees_krw: Money | None = None
    rate_kind: Literal['fixed', 'variable_assumed']


def schedule(data: LoanInput) -> list[dict]:
    p, n, i = data.principal_krw, data.term_months, pct(data.annual_rate_pct)/12
    balance = p
    payment = (won(D(p)/n) if i == 0 else won(D(p)*i/(1-(1+i)**(-n)))) if data.repayment_method == 'equal_payment' else None
    rows = []
    for month in range(1, n+1):
        interest = won(D(balance)*i)
        if month == n:
            principal = balance
        elif data.repayment_method == 'bullet':
            principal = 0
        elif data.repayment_method == 'equal_principal':
            principal = min(balance, (p*month)//n - (p*(month-1))//n)
        else:
            principal = min(balance, max(0, payment-interest))
        balance -= principal
        rows.append({'month': month, 'principal_krw': principal, 'interest_krw': interest,
                     'payment_krw': principal+interest, 'remaining_debt_krw': balance})
    return rows


@fund_tool('loans')
def calculate_loan_schedule(data: LoanInput) -> dict:
    """연이율/12, 월별 원 단위 반올림, 마지막 달 잔액 정산. 만기일시는 마지막 달 원금 상환 포함. 변동금리는 고정된 가정으로만 계산."""
    rows = schedule(data)
    interest = sum(r['interest_krw'] for r in rows)
    return {'schedule': rows, 'first_month_payment_krw': rows[0]['payment_krw'],
            'last_month_payment_krw': rows[-1]['payment_krw'], 'total_principal_krw': data.principal_krw,
            'total_interest_krw': interest, 'total_payment_krw': data.principal_krw+interest,
            'total_cost_krw': None if data.fees_krw is None else interest+data.fees_krw,
            'fees_krw': data.fees_krw,
            'warnings': (['부대비용 미확인: 총비용 확정 불가'] if data.fees_krw is None else []) +
                        (['변동금리를 평가 기간 동안 일정하다고 가정'] if data.rate_kind == 'variable_assumed' else []),
            'assumptions': ['월말 상환, 명목 연이율/12, 원 단위 이자 및 납입액 반올림']}


class EarlyRepaymentInput(LoanInput):
    prepayment_krw: PositiveMoney
    prepayment_fee_krw: Money
    after_term_months: Months


@fund_tool('loans')
def calculate_early_repayment(data: EarlyRepaymentInput) -> dict:
    """기존 대출의 지금 즉시 부분/전액 상환 후 남은 기간을 명시하여 이자 절감액을 계산한다. 실제 약정의 상환 기간 변경/수수료 확인 필요."""
    if data.prepayment_krw > data.principal_krw:
        raise Blocked(['prepayment_krw'], '조기상환액이 대출 잔액을 초과합니다.')
    if data.after_term_months > data.term_months:
        raise Blocked(['after_term_months'], '조기상환 후 기간이 기존 잔여기간을 초과합니다.')
    loan = {k:v for k,v in data.model_dump().items() if k in LoanInput.model_fields}
    before = calculate_loan_schedule(loan)
    remaining = data.principal_krw-data.prepayment_krw
    after = calculate_loan_schedule({**loan, 'principal_krw':remaining,'term_months':data.after_term_months}) if remaining else None
    saved = before['total_interest_krw']-(after['total_interest_krw'] if after else 0)
    return {'remaining_debt_krw': remaining, 'interest_saved_krw': saved,
            'net_saving_krw': saved-data.prepayment_fee_krw,
            'immediate_cash_outflow_krw': data.prepayment_krw+data.prepayment_fee_krw,
            'before':before, 'after':after, 'warnings':before['warnings']}


class LoanCapacityInput(Input):
    monthly_payment_budget_krw: Money
    annual_rate_pct: Rate
    term_months: Months
    repayment_method: Method
    rate_kind: Literal['fixed','variable_assumed']
    principal_limit_krw: Money


@fund_tool('loans')
def solve_loan_capacity(data: LoanCapacityInput) -> dict:
    """확인된 상한 내에서 모든 월 상환액(만기 원금 포함)이 예산 이하인 보수적 대출 원금과 이론 상한을 계산한다. 금융기관 승인 한도/DSR 판정은 아님."""
    # 반올림된 원리금균등 스케줄의 마지막 정산액은 원금에 대해 비단조일 수 있어
    # 보수적인 정수 월 납입 규칙(이론 상환액 올림 + 마지막 달 정산)을 사용한 상한을 구한다.
    i=pct(data.annual_rate_pct)/12; n=data.term_months; budget=data.monthly_payment_budget_krw
    if data.repayment_method=='bullet':
        bound=int(D(budget)/(1+i))
    elif data.repayment_method=='equal_principal':
        bound=int(D(budget)/(D(1)/n+i))
    elif i==0:
        bound=budget*n
    else:
        bound=int(D(budget)*(1-(1+i)**(-n))/i)
    # 연산 결과는 이론적 후보액. 실제 반올림 스케줄로 재검사하고 초과 시 하향 조정한다.
    principal=min(data.principal_limit_krw,max(0,bound))
    # 원 단위 반올림 오차로 마지막 정산이 커질 수 있다. n+2원 이상 여유를 두면
    # 일반 월 이자 반올림 오차를 대부분 제거하되 실제 스케줄로 최종 검증한다.
    params={'annual_rate_pct':data.annual_rate_pct,'term_months':n,'repayment_method':data.repayment_method,'rate_kind':data.rate_kind,'fees_krw':None}
    def fits(p):
        return not p or max(r['payment_krw'] for r in calculate_loan_schedule({**params,'principal_krw':p})['schedule'])<=budget
    if not fits(principal):
        # 보수적 감소. 정확 최대값을 주장하지 않는다(반올림 비단조).
        step=max(1,n+2); attempts=0
        while principal and not fits(principal) and attempts<64:
            principal=max(0,principal-step);step*=2;attempts+=1
        if not fits(principal):principal=0
    return {'affordable_principal_krw':principal,'theoretical_upper_bound_krw':min(data.principal_limit_krw,max(0,bound)),
            'max_payment_krw':0 if not principal else max(r['payment_krw'] for r in calculate_loan_schedule({**params,'principal_krw':principal})['schedule']),
            'warnings':['금융기관 심사 한도가 아닌 상환예산의 보수적 추정; 수수료 및 실제 약정 별도'],
            'assumptions':['월별 상환액 예산에 만기 일시 상환도 포함; 반올림 오차 때문에 정확 최대 원금은 보장하지 않음']}
