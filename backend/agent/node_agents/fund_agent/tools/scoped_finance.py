"""Fund's normal registered-tool contracts for verified Supervisor scopes."""
from typing import Literal
from ..runtime.core import Input, Money, PositiveMoney, Months, Rate, Blocked, fund_tool
from .loans import calculate_loan_schedule
from . import scoped_math


class HousingCostInput(Input):
    horizon_months: Months
    available_cash_krw: Money
    deposit_krw: Money
    monthly_rent_krw: Money
    fees_krw: Money
    loan_annual_rate_pct: Rate
    housing_kind: Literal['rent', 'jeonse']


@fund_tool('scoped_scenarios')
def calculate_scoped_housing_cost(data: HousingCostInput) -> dict:
    """Compare one scoped rent or fixed-rate interest-only jeonse assumption."""
    try:
        return scoped_math.housing(**data.model_dump())
    except ValueError as exc:
        raise Blocked(['available_cash_krw', 'housing_kind'], str(exc)) from exc


class ReallocationInput(Input):
    horizon_months: Months
    available_cash_krw: Money
    monthly_free_budget_krw: Money
    a_keep_value_krw: Money
    a_net_refund_krw: Money
    a_monthly_due_krw: Money
    b_keep_value_krw: Money
    b_net_refund_krw: Money
    b_monthly_due_krw: Money
    a_action: Literal['keep', 'terminate']
    b_action: Literal['keep', 'terminate']


@fund_tool('scoped_scenarios')
def calculate_scoped_reallocation(data: ReallocationInput) -> dict:
    """Calculate two identified contracts' explicit keep/terminate values and free budget."""
    return scoped_math.reallocation(**data.model_dump())


class GoalDebtInput(Input):
    target_amount_krw: Money
    initial_goal_assets_krw: Money
    monthly_free_budget_krw: Money
    horizon_months: Months
    loan_balance_krw: PositiveMoney
    loan_annual_rate_pct: Rate
    loan_term_months: Months
    loan_repayment_method: Literal['equal_payment', 'equal_principal', 'bullet']
    extra_repayment_fee_krw: Money
    extra_repayment_permission: Literal['allowed']
    savings_share_pct: Literal[0, 50, 100]


@fund_tool('scoped_scenarios')
def calculate_scoped_goal_debt(data: GoalDebtInput) -> dict:
    """Compare the same free budget under explicit fixed-rate debt assumptions."""
    args = data.model_dump()
    term = args.pop('loan_term_months')
    method = args.pop('loan_repayment_method')
    args.pop('extra_repayment_permission')
    base = calculate_loan_schedule({'principal_krw': data.loan_balance_krw,
        'annual_rate_pct': data.loan_annual_rate_pct, 'term_months': term,
        'repayment_method': method, 'rate_kind': 'fixed', 'fees_krw': None})
    try:
        return scoped_math.goal_debt(**args, mandatory_payments=[r['payment_krw'] for r in base['schedule']])
    except ValueError as exc:
        raise Blocked(['loan_balance_krw', 'loan_repayment_method'], str(exc)) from exc


class GoalFundingInput(Input):
    target_amount_krw: Money
    initial_goal_assets_krw: Money
    monthly_free_budget_krw: Money
    horizon_months: Months
    loan_annual_rate_pct: Rate
    loan_term_months: Months
    loan_repayment_method: Literal['equal_payment', 'equal_principal', 'bullet']
    loan_fees_krw: Money
    post_goal_monthly_budget_krw: Money


@fund_tool('scoped_scenarios')
def calculate_scoped_goal_funding(data: GoalFundingInput) -> dict:
    """Evaluate a hypothetical positive spending gap; never count borrowing as savings."""
    args = data.model_dump()
    rate, term, method = (args.pop(k) for k in ('loan_annual_rate_pct', 'loan_term_months', 'loan_repayment_method'))
    gap = max(0, data.target_amount_krw - data.initial_goal_assets_krw - data.monthly_free_budget_krw*data.horizon_months)
    payments, interest = [], 0
    if gap:
        loan = calculate_loan_schedule({'principal_krw': gap, 'annual_rate_pct': rate, 'term_months': term,
            'repayment_method': method, 'rate_kind': 'fixed', 'fees_krw': None})
        payments = [r['payment_krw'] for r in loan['schedule']]
        interest = loan['total_interest_krw']
    return scoped_math.funding(**args, payments=payments, interest_total=interest)
