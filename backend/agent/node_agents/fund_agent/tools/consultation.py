"""Typed Fund tools; discovered by the existing registry and replayed by Reflection."""
from decimal import Decimal
from typing import Literal
from pydantic import Field
from ..runtime.core import Input, Money, Months, Rate, Blocked, fund_tool
from agent.node_agents.fund_agent.runtime.arithmetic import savings_principal, deposit_allocation, housing_gap, schedule_goals, termination_estimate, switch_break_even

class SavingsPrincipal(Input):
    monthly_contribution_krw: Money
    term_months: Months

@fund_tool('deposit_savings')
def calculate_savings_principal(data: SavingsPrincipal) -> dict:
    """Interest-free principal of regular monthly savings contributions."""
    return {'monthly_contribution_krw':data.monthly_contribution_krw,'term_months':data.term_months,'principal_krw':savings_principal(data.monthly_contribution_krw,data.term_months)}

class DepositAllocation(Input):
    deposit_total_krw: Money
    emergency_reserve_krw: Money

@fund_tool('deposit_savings')
def calculate_deposit_allocation(data: DepositAllocation) -> dict:
    """Keep emergency reserves liquid; compute only the remaining investable amount."""
    try: principal=deposit_allocation(data.deposit_total_krw,data.emergency_reserve_krw)
    except ValueError:raise Blocked(['emergency_reserve_krw'],'Emergency reserve exceeds total funds.')
    return {'deposit_total_krw':data.deposit_total_krw,'emergency_reserve_krw':data.emergency_reserve_krw,'principal_krw':principal}

class HousingGap(Input):
    jeonse_deposit_krw: Money
    own_funds_krw: Money

@fund_tool('loans')
def calculate_housing_funding_gap(data: HousingGap) -> dict:
    """Funding gap only; it is NOT approved loan amount or eligibility."""
    return {'jeonse_deposit_krw':data.jeonse_deposit_krw,'own_funds_krw':data.own_funds_krw,'funding_gap_krw':housing_gap(data.jeonse_deposit_krw,data.own_funds_krw),'warnings':['Required funds are not an approved loan amount.']}

class Goal(Input):
    goal_ref: str = Field(min_length=1,max_length=100,pattern=r'^[A-Za-z0-9_-]+$')
    target_amount_krw: Money
    term_months: Months
    initial_goal_assets_krw: Money = 0

class GoalSchedule(Input):
    monthly_budget_krw: Money
    goals: list[Goal] = Field(min_length=1,max_length=12)

@fund_tool('goals')
def allocate_goal_schedule(data: GoalSchedule) -> dict:
    """Allocate fixed monthly savings by earliest goal deadline, keep additional freed funds liquid. Do not double count goals or silently vary fixed installments."""
    try:return schedule_goals(data.monthly_budget_krw,[g.model_dump() for g in data.goals])
    except ValueError:raise Blocked(['goals'],'Distinct valid goals required.')

class TerminationEstimate(Input):
    monthly_contribution_krw: Money
    paid_months: Months
    assumed_early_termination_rate_pct: Rate
    contribution_timing: Literal['beginning','end']

@fund_tool('deposit_savings')
def estimate_savings_termination(data: TerminationEstimate) -> dict:
    """Conditional simplified early termination estimate using explicitly provided rate and timing only. Never an actual contract refund."""
    return termination_estimate(data.monthly_contribution_krw,data.paid_months,data.assumed_early_termination_rate_pct,data.contribution_timing)

class StrategyPosition(Input):
    position_id: str = Field(min_length=1,max_length=64,pattern=r'^[A-Za-z0-9_-]+$')
    principal_krw: Money
    value_krw: Money

class StrategyAssets(Input):
    horizon_months: Months
    principal_krw: Money
    positions: list[StrategyPosition] = Field(min_length=1,max_length=10)
    amount_basis: Literal['gross','net']

@fund_tool('deposit_savings')
def calculate_strategy_assets(data: StrategyAssets) -> dict:
    """One strategy's assets at the comparison point: sums positions already valued by other tools at that point. principal_krw is the strategy's total invested principal and must equal the positions' principal, so two strategies with the same principal and horizon are comparable."""
    if len({p.position_id for p in data.positions})!=len(data.positions):raise Blocked(['positions'],'Duplicate position.')
    if sum(p.principal_krw for p in data.positions)!=data.principal_krw:
        raise Blocked(['principal_krw','positions'],'Positions do not add up to the strategy principal.')
    total=sum(p.value_krw for p in data.positions)
    return {'horizon_months':data.horizon_months,'amount_basis':data.amount_basis,'principal_krw':data.principal_krw,
            'projected_total_assets_krw':total,'total_product_interest_krw':total-data.principal_krw}

class SwitchBreakEven(Input):
    monthly_contribution_krw: Money
    contract_term_months: Months
    elapsed_months: Months
    annual_rate_pct: Rate
    assumed_early_termination_rate_pct: Rate = Decimal(0)

@fund_tool('deposit_savings')
def calculate_switch_break_even_rate(data: SwitchBreakEven) -> dict:
    """Break-even new rate for terminating a savings contract: the lowest rate, applied to both the re-deposited refund and a new savings of the same monthly amount for the remaining months, at which switching matches keeping the contract to maturity. Simple interest, start-of-month contributions, before tax. Without a verified early-termination rate the refund is the paid principal only (conservative), so the threshold is an upper bound."""
    if data.elapsed_months>=data.contract_term_months:raise Blocked(['elapsed_months'],'No remaining months to compare.')
    out=switch_break_even(data.monthly_contribution_krw,data.contract_term_months,data.elapsed_months,data.annual_rate_pct,data.assumed_early_termination_rate_pct)
    basis=('해지이율 미확인: 환급액을 납입원금으로 가정한 보수적 기준(실제 해지이자가 있으면 기준 금리는 더 낮아짐)'
           if data.assumed_early_termination_rate_pct==0 else f'가정 해지이율 {data.assumed_early_termination_rate_pct}% 기준')
    return {**out,'annual_rate_pct':data.annual_rate_pct,
            'assumptions':['재예치와 신규 적금에 같은 금리, 단리·월초 납입·세전 기준. 우대 조건·세금·수수료 미반영.',basis]}
