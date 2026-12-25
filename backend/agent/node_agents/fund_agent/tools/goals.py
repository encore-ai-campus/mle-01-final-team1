"""목표 부족액, 정액 적금 납입액 역산, 복수 목표 월별 예산 배분."""
from __future__ import annotations
from typing import Literal
from decimal import Decimal as D
from pydantic import Field
from ..runtime.core import Input, Money, Months, Rate, Compounds, MAX_MONEY, fund_tool, Blocked
from .deposits import SavingsInput, calculate_savings_maturity


class GoalAmountInput(Input):
    target_amount_krw: Money
    initial_goal_assets_krw: Money
    months: Months
    monthly_contribution_krw: Money
    usable_support_krw: Money = 0
    goal_ref: str | None = Field(default=None, min_length=1)
    separate_topup_principal_krw: Money = 0


@fund_tool('goals')
def calculate_goal_amount(data: GoalAmountInput) -> dict:
    """이자 미반영 목표 달성률·부족액·필요 월 적립액. 초기자금과 지원금은 목표에 실제 배정 가능한 별도 금액만 사용한다."""
    base = data.initial_goal_assets_krw + data.usable_support_krw + data.separate_topup_principal_krw
    total = base + data.monthly_contribution_krw * data.months
    need = max(0, data.target_amount_krw-base)
    return {'projected_goal_amount_krw':total,'funding_gap_krw':max(0,data.target_amount_krw-total),
            'required_monthly_contribution_krw':(need+data.months-1)//data.months,
            'goal_achieved': total>=data.target_amount_krw,
            'achievement_pct': None if data.target_amount_krw==0 else D(total)*100/data.target_amount_krw,
            'assumptions':['이자 미반영; 초기 목표 자금과 지원금 중복 없음'],
            **({'goal_ref':data.goal_ref, 'term_months':data.months,
                'target_amount_krw':data.target_amount_krw,
                'initial_goal_assets_krw':data.initial_goal_assets_krw,
                'monthly_allocation_krw':data.monthly_contribution_krw,
                'separate_topup_principal_krw':data.separate_topup_principal_krw} if data.goal_ref else {})}


class SavingsGoalInput(Input):
    target_amount_krw: Money
    initial_goal_assets_krw: Money
    usable_support_krw: Money = 0
    term_months: Months
    annual_rate_pct: Rate
    interest_type: Literal['simple','compound']
    contribution_timing: Literal['beginning','end']
    compounds_per_year: Compounds | None = None
    tax_rate_pct: Rate | None = None
    amount_basis: Literal['gross','net']
    monthly_budget_krw: Money
    monthly_limit_krw: Money | None = None
    goal_ref: str | None = Field(default=None, min_length=1)
    separate_topup_principal_krw: Money = 0


@fund_tool('goals')
def solve_savings_goal(data: SavingsGoalInput) -> dict:
    """동일 만기 적금의 목표 금액을 역산한다. 원 단위 실제 순방향 함수를 이분 탐색하여 최소 필요 납입액을 찾고 예산·확인된 한도와 비교한다."""
    if data.amount_basis=='net' and data.tax_rate_pct is None:
        raise Blocked(['tax_rate_pct'],'세후 목표 역산에는 세율이 필요합니다.')
    params={k:v for k,v in data.model_dump().items() if k in SavingsInput.model_fields}
    key='net_maturity_krw' if data.amount_basis=='net' else 'gross_maturity_krw'
    base=data.initial_goal_assets_krw+data.usable_support_krw+data.separate_topup_principal_krw
    def f(m): return base+calculate_savings_maturity({**params,'monthly_contribution_krw':m})[key]
    # 단조 함수에서 최소 원 단위 납입액을 탐색한다. 복리 공식을 LLM에 맡기지 않는다.
    lo, hi=0,min(MAX_MONEY,max(0,data.target_amount_krw-base))
    while lo<hi:
        mid=(lo+hi)//2
        if f(mid)>=data.target_amount_krw: hi=mid
        else: lo=mid+1
    required=lo
    cap=data.monthly_budget_krw if data.monthly_limit_krw is None else min(data.monthly_budget_krw,data.monthly_limit_krw)
    maturity=calculate_savings_maturity({**params,'monthly_contribution_krw':cap})
    attainable=base+maturity[key]
    return {'required_monthly_contribution_krw':required,'max_monthly_contribution_krw':cap,
            'projected_goal_amount_krw':attainable,'amount_basis':data.amount_basis,
            'achievement_pct':None if data.target_amount_krw==0 else D(attainable)*100/data.target_amount_krw,'funding_gap_krw':max(0,data.target_amount_krw-attainable),
            'goal_achieved':attainable>=data.target_amount_krw,
            'limit_verified':data.monthly_limit_krw is not None,
            'warnings':['상품 월 한도 미확인: 예산 기준의 조건부 계산'] if data.monthly_limit_krw is None else [],
            'assumptions':['초기 목표 자금과 지원금은 별도로 유지; 목표일=적금 만기일']
                + (['별도 추가 저축은 원금만 포함; 상품 이자 중복 적용 없음'] if data.separate_topup_principal_krw else []),
            **({'goal_ref':data.goal_ref,'term_months':data.term_months,
                'target_amount_krw':data.target_amount_krw,'initial_goal_assets_krw':data.initial_goal_assets_krw,
                'monthly_allocation_krw':cap,'separate_topup_principal_krw':data.separate_topup_principal_krw,
                'principal_krw':base+cap*data.term_months,
                'net_interest_krw' if data.amount_basis=='net' else 'gross_interest_krw':maturity['net_interest_krw' if data.amount_basis=='net' else 'gross_interest_krw']} if data.goal_ref else {})}


class GoalAllocation(Input):
    goal_ref: str = Field(min_length=1)
    target_amount_krw: Money
    allocated_initial_krw: Money
    months: Months
    priority: int = Field(strict=True,ge=1)


class AllocationInput(Input):
    available_assets_krw: Money
    monthly_budget_krw: Money
    goals: list[GoalAllocation] = Field(min_length=1,max_length=20)


@fund_tool('goals')
def allocate_goal_budget(data: AllocationInput) -> dict:
    """복수 목표를 명시된 우선순위 순서로 배정한다. 같은 초기 자금/월 예산의 중복 사용 방지. 만기 후 재배정·복합 최적화는 하지 않는다."""
    if len({g.goal_ref for g in data.goals}) != len(data.goals):
        raise Blocked(['goals'],'동일 목표 ID 중복')
    if sum(g.allocated_initial_krw for g in data.goals)>data.available_assets_krw:
        raise Blocked(['goals','available_assets_krw'],'목표 초기 배정액이 가용자산을 초과합니다.')
    budget=data.monthly_budget_krw; rows=[]
    for g in sorted(data.goals,key=lambda g:(g.priority,g.goal_ref)):
        need=max(0,g.target_amount_krw-g.allocated_initial_krw)
        m=min(budget,(need+g.months-1)//g.months)
        budget-=m
        amount=g.allocated_initial_krw+m*g.months
        rows.append({'goal_ref':g.goal_ref,'months':g.months,'monthly_allocation_krw':m,
                     'projected_goal_amount_krw':amount,'funding_gap_krw':max(0,g.target_amount_krw-amount)})
    return {'roadmap':rows,'unallocated_monthly_budget_krw':budget,
            'assumptions':['고정 월 배정, 이자 미반영, 우선순위 순서, 만기 이후 재배정 미반영']}


class GoalPeriodInput(Input):
    target_amount_krw: Money
    initial_goal_assets_krw: Money
    monthly_contribution_krw: Money
    usable_support_krw: Money = 0
    max_months: Months


@fund_tool('goals')
def solve_goal_period(data: GoalPeriodInput) -> dict:
    """이자 제외 기준으로 필요한 저축 기간을 역산한다. 상품 만기 이후의 금리를 임의 연장하지 않는다."""
    gap=max(0,data.target_amount_krw-data.initial_goal_assets_krw-data.usable_support_krw)
    months=0 if gap==0 else (None if data.monthly_contribution_krw==0 else (gap+data.monthly_contribution_krw-1)//data.monthly_contribution_krw)
    return {'required_months':months,'achievable_within_horizon':months is not None and months<=data.max_months,
            'funding_gap_at_horizon_krw':max(0,gap-data.monthly_contribution_krw*data.max_months),
            'assumptions':['이자 미반영; 지원금은 평가 기간 전 사용 가능한 별도 금액']}


from calendar import monthrange
from datetime import date


class TargetHorizonInput(Input):
    as_of: date
    target_date: date
    target_date_precision: Literal['year','month','day'] | None = None


@fund_tool('goals')
def calculate_target_horizon(data: TargetHorizonInput) -> dict:
    """Profile State의 목표일을 기준일 대비 완전한 달력 개월 수로 변환한다. 월말 보정, 부분월 내림, 과거 기한은 0개월. 납입 가능 횟수는 상품 납입일 규칙으로 별도 확인한다."""
    start,end=data.as_of,data.target_date
    months=max(0,(end.year-start.year)*12+end.month-start.month)
    def add_months(m):
        idx=start.year*12+start.month-1+m
        y,mm=divmod(idx,12);mm+=1
        return date(y,mm,min(start.day,monthrange(y,mm)[1]))
    if months and add_months(months)>end:months-=1
    return {'target_period_months':months,'as_of':start.isoformat(),'target_date':end.isoformat(),
            'target_date_precision':data.target_date_precision,
            'warnings':['이미 지난 목표일입니다.'] if end<start else [],
            'assumptions':['완전한 달력 개월 기준, 연·월 정밀도는 실제 확정일을 의미하지 않음']}
