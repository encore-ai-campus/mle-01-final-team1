"""Pure financial arithmetic for the bounded scenario recipes. KRW, no I/O."""
from decimal import Decimal, ROUND_HALF_UP


def won(value):
    return int(Decimal(value).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def housing(*, horizon_months, available_cash_krw, deposit_krw, fees_krw,
            monthly_rent_krw, loan_annual_rate_pct, housing_kind):
    if fees_krw > available_cash_krw:
        raise ValueError('cash does not cover explicit fees')
    cash = available_cash_krw - fees_krw
    own = min(cash, deposit_krw)
    gap = deposit_krw - own
    if housing_kind == 'rent' and (gap or loan_annual_rate_pct):
        raise ValueError('rent deposit financing is not supported')
    if housing_kind == 'jeonse' and monthly_rent_krw:
        raise ValueError('mixed rent and jeonse is not supported')
    monthly_interest = won(Decimal(gap) * Decimal(str(loan_annual_rate_pct)) / 1200)
    total_cost = fees_krw + horizon_months * (monthly_rent_krw + monthly_interest)
    return {'horizon_months': horizon_months, 'housing_total_cost_krw': total_cost,
            'monthly_housing_cost_krw': monthly_rent_krw + monthly_interest,
            'monthly_loan_interest_krw': monthly_interest,
            'locked_own_deposit_krw': own, 'refundable_deposit_krw': deposit_krw,
            'remaining_cash_krw': cash - own, 'loan_principal_krw': gap,
            'remaining_loan_principal_krw': gap,
            'assumptions': ['보증금 전액 반환 가정; 원금은 비용이 아님. 대출은 고정금리 만기일시상환 가정. 기회비용·변동금리·추가비용 제외. 실제 대출 승인 아님.']}


def reallocation(*, horizon_months, available_cash_krw, monthly_free_budget_krw,
                 a_keep_value_krw, a_net_refund_krw, a_monthly_due_krw,
                 b_keep_value_krw, b_net_refund_krw, b_monthly_due_krw, a_action, b_action):
    keep = [(a_keep_value_krw, a_net_refund_krw, a_monthly_due_krw, a_action),
            (b_keep_value_krw, b_net_refund_krw, b_monthly_due_krw, b_action)]
    due = sum(c for _, _, c, action in keep if action == 'keep')
    if due > monthly_free_budget_krw:
        # Never report a feasible future balance from an unaffordable plan.
        return {'horizon_months': horizon_months, 'monthly_required_krw': due,
                'monthly_budget_shortfall_krw': due-monthly_free_budget_krw, 'feasible': False,
                'warnings': ['유지에 필요한 월 납입액이 확인된 예산을 초과합니다.']}
    retained = sum(k for k, _, _, action in keep if action == 'keep')
    refund = sum(r for _, r, _, action in keep if action == 'terminate')
    cash = available_cash_krw + refund + (monthly_free_budget_krw-due)*horizon_months
    return {'horizon_months': horizon_months, 'monthly_required_krw': due,
            'monthly_remaining_budget_krw': monthly_free_budget_krw-due,
            'immediate_net_refunds_krw': refund, 'retained_contract_value_krw': retained,
            'remaining_cash_krw': cash, 'comparison_assets_krw': cash + retained, 'feasible': True,
            'assumptions': ['유지 수령액은 종료일까지 납입분을 이미 포함한 확인된 순액; 해지 순환급금 및 잔여 예산은 현금 보관(이자 없음). 실제 거래 아님.']}


def goal_debt(*, target_amount_krw, initial_goal_assets_krw, monthly_free_budget_krw,
              horizon_months, loan_balance_krw, loan_annual_rate_pct,
              extra_repayment_fee_krw, savings_share_pct, mandatory_payments):
    if type(savings_share_pct) is not int or not 0 <= savings_share_pct <= 100 or loan_balance_krw <= 0:
        raise ValueError('unsupported allocation')
    balance = loan_balance_krw
    savings = initial_goal_assets_krw
    total_interest = total_fees = extra_paid = released = 0
    rate = Decimal(str(loan_annual_rate_pct)) / 1200
    for month in range(horizon_months):
        mandatory = mandatory_payments[month] if month < len(mandatory_payments) else 0
        interest = won(Decimal(balance)*rate)
        required = min(mandatory, balance + interest)
        if required < interest:
            raise ValueError('mandatory payment cannot cover interest')
        balance -= required - interest
        total_interest += interest
        released += mandatory - required
        # The same original cash budget is used in every strategy. Freed
        # contractual payments become savings; no new loan or asset return.
        savings += mandatory - required
        budget = monthly_free_budget_krw
        to_debt = budget * (100-savings_share_pct) // 100
        extra = min(balance, max(0, to_debt - extra_repayment_fee_krw))
        fee = extra_repayment_fee_krw if extra else 0
        balance -= extra
        total_fees += fee
        extra_paid += extra
        savings += budget - extra - fee
    return {'horizon_months': horizon_months, 'projected_goal_amount_krw': savings,
            'funding_gap_krw': max(0, target_amount_krw-savings),
            'remaining_debt_krw': balance, 'net_position_krw': savings-balance,
            'total_interest_krw': total_interest, 'total_prepayment_fees_krw': total_fees,
            'extra_principal_repaid_krw': extra_paid, 'released_mandatory_cash_krw': released,
            'goal_achieved': savings >= target_amount_krw,
            'assumptions': ['고정금리·월말 추가상환, 기존 의무상환 일정의 현금예산 유지, 완제 후 남은 상환예산도 목표저축으로 전환. 저축 이자 미반영. 비중은 비교용 표본이며 실제 약정 변경 아님.']}


def funding(*, target_amount_krw, initial_goal_assets_krw, monthly_free_budget_krw, horizon_months,
            loan_fees_krw, post_goal_monthly_budget_krw, payments, interest_total):
    saved = initial_goal_assets_krw + monthly_free_budget_krw*horizon_months
    gap = max(0, target_amount_krw-saved)
    if not gap:
        payments, interest_total, loan_fees_krw = [], 0, 0
    max_payment = max(payments, default=0)
    # Upfront fees require additional cash; do not quietly finance them.
    fees_available = max(0, saved-target_amount_krw)
    affordable = max_payment <= post_goal_monthly_budget_krw and loan_fees_krw <= fees_available
    return {'horizon_months': horizon_months, 'projected_goal_amount_krw': saved,
            'funding_gap_krw': gap, 'hypothetical_loan_principal_krw': gap,
            'monthly_max_loan_payment_krw': max_payment, 'loan_total_interest_krw': interest_total,
            'loan_total_cost_krw': interest_total+loan_fees_krw,
            'upfront_fee_shortfall_krw': max(0, loan_fees_krw-fees_available),
            'monthly_payment_shortfall_krw': max(0, max_payment-post_goal_monthly_budget_krw),
            'feasible': affordable, 'goal_achieved': saved >= target_amount_krw,
            'assumptions': ['대출은 목표 지출일의 부족액만 가정; 순저축에 합산하지 않음. 별도 선납 수수료에 필요한 현금도 확인. 실제 상품·승인·DSR 판정 아님.']}
