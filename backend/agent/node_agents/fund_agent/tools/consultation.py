"""Typed Fund tools; discovered by the existing registry and replayed by Reflection."""
from typing import Literal
from pydantic import Field
from ..runtime.core import Input, Money, Months, Rate, Blocked, fund_tool
from agent.node_agents.fund_agent.runtime.arithmetic import savings_principal, deposit_allocation, housing_gap, schedule_goals, termination_estimate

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
