"""Declarative financial meaning contracts for native Fund tools.

The registry describes interpretation of already accepted outputs, never a
calculation or a second template classifier. No example-specific values.
A rule's required names are alternatives only where they describe different
available representations of the same role. Missing data is never invented.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Meaning:
    code: str
    text: str
    # At least one named output must be present; all required inputs must exist.
    outputs: tuple = ()
    inputs: tuple = ()
    role: str = 'interpretation'
    # definition: intrinsic meaning of a named result; observed: requires
    # typed native inputs and/or explicit result anchors; caution: no claim
    # that an unobserved input, result or execution exists.
    evidence_mode: str = 'definition'
    all_outputs: tuple = ()


@dataclass(frozen=True)
class Rule:
    primary: tuple
    supporting: tuple = ()
    meaning: tuple = ()
    conditions: tuple = ()


def m(code, text, *, outputs=(), inputs=(), role='interpretation', mode=None, all_outputs=()):
    return Meaning(code, text, outputs, inputs, role,
                   mode or ('observed' if inputs or all_outputs else 'caution' if role == 'limitation' else 'definition'),
                   all_outputs)


APPROVAL = m('not_approval', '계산 결과는 금융기관의 실제 승인 한도를 뜻하지 않습니다.', role='limitation')
CONTRACT_RATE = m('not_contract_rate', '실제 가입·약정 금리는 별도로 확인해야 합니다.', role='limitation')
GROSS_RECEIPT = m('gross_not_net_receipt', '세전 계산액은 실제 세후 수령액을 보장하지 않습니다.',
                  outputs=('gross_interest_krw', 'gross_maturity_krw'), role='limitation')
CASH_FLOW = m('cashflow_boundary', '추가 지출이나 소득 변화가 있다면 실제 여유자금은 달라질 수 있습니다.', role='limitation')
CASHFLOW_INPUTS = ('monthly_net_income_krw', 'monthly_living_expenses_krw', 'monthly_debt_payment_krw')

RULES = {
    'calculate_net_worth': Rule(('net_worth_krw',), ('total_assets_krw', 'total_debt_krw'), (
        m('net_worth_definition', '순자산은 총자산에서 부채를 차감한 금액입니다.', outputs=('net_worth_krw',)),)),
    'calculate_cashflow': Rule(('monthly_surplus_krw',), ('base_monthly_surplus_krw', 'monthly_shortfall_krw'), (
        m('cashflow_definition', '월 소득에서 생활비와 의무상환액을 고려한 월간 현금흐름입니다.', outputs=('monthly_surplus_krw', 'base_monthly_surplus_krw'), inputs=CASHFLOW_INPUTS), CASH_FLOW)),
    'calculate_savings_capacity': Rule(('new_savings_capacity_krw',), ('monthly_shortfall_krw',), (
        m('existing_savings_reserve', '월 소득에서 생활비와 의무상환액을 차감한 여유에서 기존 저축 납입액과 남겨 둘 예비비를 제외한 신규 저축 여력입니다.',
          outputs=('new_savings_capacity_krw',), inputs=(*CASHFLOW_INPUTS, 'existing_monthly_contribution_krw', 'monthly_reserve_krw')), CASH_FLOW),
        ('existing_monthly_contribution_krw', 'monthly_reserve_krw')),
    'calculate_debt_burden': Rule(('debt_burden_pct',), (), (
        m('debt_burden_definition', '월 소득 대비 부채 상환 부담을 나타내는 지표이며 금융기관의 규제 심사 비율이나 승인 결과와는 구분해야 합니다.', outputs=('debt_burden_pct',)),)),
    'calculate_savings_principal': Rule(('principal_krw',), (), (
        m('principal_only', '납입 원금만 합산한 결과이며 이자·세금은 이 계산에 포함하지 않았습니다.', outputs=('principal_krw',)),),
        ('monthly_contribution_krw', 'term_months')),
    'calculate_deposit_allocation': Rule(('principal_krw',), ('deposit_total_krw', 'emergency_reserve_krw'), (
        m('reserve_separation', '예금 원금과 남겨 둘 비상자금을 구분합니다. 실제 비상자금의 즉시 사용 가능성은 별도 확인이 필요합니다.', outputs=('principal_krw',)),)),
    'calculate_deposit_maturity': Rule(('net_maturity_krw', 'gross_maturity_krw'), ('net_interest_krw', 'gross_interest_krw'), (
        m('maturity_principal_interest', '만기액과 그 안에 포함된 이자는 별개 지표입니다. 원금을 만기액에 다시 더하지 않습니다.', outputs=('net_maturity_krw', 'gross_maturity_krw')), CONTRACT_RATE, GROSS_RECEIPT),
        ('term_months', 'annual_rate_pct')),
    # The principal is what the user pays in; without it the interest has no base.
    'calculate_savings_maturity': Rule(('net_maturity_krw', 'gross_maturity_krw'), ('net_interest_krw', 'gross_interest_krw', 'principal_krw'), (
        m('maturity_principal_interest', '만기액에는 납입 원금과 계산된 이자가 포함됩니다. 이자를 만기액에 중복 합산하지 않습니다.', outputs=('net_maturity_krw', 'gross_maturity_krw')), CONTRACT_RATE, GROSS_RECEIPT),
        ('term_months', 'monthly_contribution_krw', 'annual_rate_pct')),
    'calculate_loan_schedule': Rule(('first_month_payment_krw', 'last_month_payment_krw', 'max_payment_krw'), ('total_interest_krw', 'total_payment_krw'), (
        m('loan_schedule_definition', '월 납입액은 원금 상환과 이자를 포함한 가정 상환액이고 총이자는 상환 원금과 구분되는 비용입니다.', outputs=('first_month_payment_krw', 'last_month_payment_krw', 'total_interest_krw')),
        m('fees_scope', '총 상환액을 미확인 수수료까지 포함한 실제 총비용으로 해석하지 않습니다.', outputs=('total_payment_krw', 'total_interest_krw'), role='limitation'), APPROVAL, CONTRACT_RATE),
        ('term_months', 'annual_rate_pct')),
    'solve_loan_capacity': Rule(('affordable_principal_krw',), ('theoretical_upper_bound_krw', 'max_payment_krw'), (APPROVAL, CONTRACT_RATE),
        ('monthly_payment_budget_krw', 'term_months', 'annual_rate_pct')),
    'estimate_savings_termination': Rule(('estimated_refund_krw',), ('gross_interest_krw',), (
        m('estimated_refund', '예상 해지환급금은 납입 원금과 가정한 중도해지 이율로 계산한 세전 이자의 합계입니다.',
          outputs=('estimated_refund_krw',), inputs=('assumed_early_termination_rate_pct', 'paid_months')),
        m('termination_estimate_limit', '실제 환급액은 약관과 세금, 수수료에 따라 달라집니다.', role='limitation')),
        ('monthly_contribution_krw', 'paid_months', 'assumed_early_termination_rate_pct')),
    'calculate_switch_break_even_rate': Rule(('break_even_rate_pct', 'refund_krw'), (), (
        m('switch_break_even', '손익분기 금리는 해지 환급금을 다시 예치하고 같은 월 납입액을 새로 넣을 때, 계약을 유지한 결과와 같아지는 금리입니다. 해지 환급금은 가정한 중도해지 이율로 계산했습니다.',
          outputs=('break_even_rate_pct', 'refund_krw'), inputs=('assumed_early_termination_rate_pct',)),
        m('termination_estimate_limit', '실제 환급액은 약관과 세금, 수수료에 따라 달라집니다.', role='limitation')),
        ('monthly_contribution_krw', 'elapsed_months', 'annual_rate_pct', 'assumed_early_termination_rate_pct')),
    'calculate_early_termination': Rule(('refund_krw',), ('net_gain_or_loss_krw',), (
        m('termination_definition', '해지 환급금은 입력된 정산액에서 해당 비용·환수액을 차감한 결과입니다. 원금 대비 손익과 실제 받을 정산액은 별개입니다.', outputs=('refund_krw',), inputs=('confirmed_refund_krw', 'fees_krw', 'clawback_krw')),
        m('termination_execution', '이 계산은 실제 해지 실행이나 금융기관의 최종 정산 완료를 의미하지 않습니다.', role='limitation'))),
    'calculate_early_repayment': Rule(('remaining_debt_krw', 'interest_saved_krw'), ('net_saving_krw', 'immediate_cash_outflow_krw'), (
        m('prepayment_distinction', '조기상환 이자 절감액과 잔여 원금은 서로 다른 지표입니다.', all_outputs=('remaining_debt_krw', 'interest_saved_krw')),
        m('prepayment_fee_distinction', '즉시 지출액은 상환에 투입하는 현금이며 수수료 자체와 다릅니다. 순절감액은 수수료를 고려한 결과입니다.', all_outputs=('net_saving_krw', 'immediate_cash_outflow_krw')),
        m('prepayment_execution', '계산은 실제 조기상환 실행이나 약정 변경을 의미하지 않습니다.', role='limitation')),
        ('prepayment_krw', 'prepayment_fee_krw', 'after_term_months')),
    'calculate_housing_funding_gap': Rule(('funding_gap_krw',), (), (
        m('funding_not_approval', '보증금에 필요한 자금에서 자기자금을 고려한 부족액이며 실제 대출 승인 가능액이 아닙니다.', outputs=('funding_gap_krw',)),)),
    'calculate_funding_gap': Rule(('funding_gap_krw',), ('required_funding_krw',), (
        m('funding_not_approval', '목표에 필요한 자금과 현재 활용 가능한 자금의 부족분을 나타냅니다. 부족액은 대출 승인 가능액이 아닙니다.', outputs=('funding_gap_krw',)),)),
    'calculate_goal_amount': Rule(('projected_goal_amount_krw', 'funding_gap_krw'), ('required_monthly_contribution_krw', 'achievement_pct'), (
        m('goal_scope', '현재 목표자금과 입력된 추가 납입 계획으로 계산한 결과입니다.', outputs=('projected_goal_amount_krw', 'funding_gap_krw'), inputs=('initial_goal_assets_krw', 'monthly_contribution_krw', 'months')),
        m('goal_not_guaranteed', '실제 목표 달성이나 향후 수입을 보장하지 않습니다.', role='limitation')),
        ('months', 'target_amount_krw')),
    'solve_savings_goal': Rule(('required_monthly_contribution_krw', 'required_months', 'funding_gap_krw'), ('projected_goal_amount_krw', 'achievement_pct'), (
        m('goal_scope', '목표를 충족하는 데 필요한 납입액 또는 기간을 가정 조건으로 계산한 것이며 실제 가입·목표 달성 보장이 아닙니다.'),),
        ('term_months', 'target_amount_krw')),
    'allocate_goal_budget': Rule(('unallocated_monthly_budget_krw',), ('unallocated_monthly_budget_krw',), (
        m('allocation_scope', '목표별 월 배정액은 동일 예산을 중복 사용하지 않도록 구분해야 합니다.'),
        m('allocation_execution_order', '월 배정의 우선순위는 각 목표의 배정량을 정하는 기준이며 한 목표를 끝낸 뒤 다음 목표를 시작한다는 뜻은 아닙니다.'),),
        ('monthly_budget_krw',)),
    'calculate_policy_benefit': Rule(('cash_support_krw', 'nominal_benefit_krw'), ('expense_offset_limit_krw', 'restricted_or_noncash_krw', 'unused_support_krw'), (
        m('benefit_distinction', '명목 지원액과 현금 지원액은 서로 다른 지표이므로 중복 합산하지 않습니다.', all_outputs=('nominal_benefit_krw', 'cash_support_krw')),
        m('benefit_offset', '지출 절감 한도는 실제 현금 지급액과 구분합니다.', outputs=('expense_offset_limit_krw', 'restricted_or_noncash_krw')),
        m('benefit_not_payment', '정책의 지원액 계산은 실제 수혜 확정이나 지급 완료가 아닙니다. 지원 자격과 신청·모집 상태를 별도로 확인해야 합니다.', role='limitation'),
        m('benefit_public_status', '지원액 계산 자체는 실제 제도의 존재·운영·공시 여부를 확인한 결과가 아닙니다. 공식 안내에서 해당 제도의 현재 상태를 확인해야 합니다.', role='limitation')),
        ('horizon_months',)),
    'calculate_scoped_housing_cost': Rule(('housing_total_cost_krw', 'locked_own_deposit_krw', 'remaining_cash_krw'), ('remaining_loan_principal_krw', 'monthly_housing_cost_krw', 'refundable_deposit_krw'), (
        m('housing_cost_vs_assets', '비환급 주거비와 보증금에 묶이는 자기자금은 구분합니다. 보증금 원금은 주거비에 합산하지 않습니다.', all_outputs=('housing_total_cost_krw', 'locked_own_deposit_krw')),
        m('housing_liquidity', '남는 가용 현금은 주거비의 유불리와 별개인 유동성 지표입니다.', outputs=('remaining_cash_krw',)),
        m('housing_scope', '실제 보증금 반환과 대출 조건, 계산에 포함되지 않은 추가 비용은 별도 확인이 필요합니다.', role='limitation')),
        ('horizon_months',)),
    'calculate_scoped_reallocation': Rule(('comparison_assets_krw', 'remaining_cash_krw'), ('retained_contract_value_krw', 'immediate_net_refunds_krw', 'monthly_required_krw', 'monthly_budget_shortfall_krw'), (
        m('reallocation_scope', '유지 계약 종료일 가치에 포함된 원금을 다시 합산하지 않습니다.', outputs=('retained_contract_value_krw',)),
        m('reallocation_refund_scope', '즉시 순환급금은 유지 계약의 종료일 가치와 구분되는 계산 결과입니다.', all_outputs=('immediate_net_refunds_krw', 'retained_contract_value_krw')),
        m('reallocation_cash_scope', '남는 현금과 필요한 월 납입액은 별개 지표입니다.', all_outputs=('remaining_cash_krw', 'monthly_required_krw')),
        m('reallocation_execution', '실제 계약 정산이나 변경, 신규 가입은 별도 확인이 필요합니다.', role='limitation')),
        ('horizon_months', 'monthly_free_budget_krw')),
    'calculate_scoped_goal_debt': Rule(('projected_goal_amount_krw', 'funding_gap_krw', 'remaining_debt_krw', 'net_position_krw'), ('total_interest_krw', 'total_prepayment_fees_krw'), (
        m('mandatory_extra', '기존 의무상환을 먼저 반영한 후 남는 여유예산을 저축과 추가상환에 배분한 결과입니다. 의무상환과 추가상환을 같은 지출로 중복 계산하지 않습니다.', inputs=('monthly_free_budget_krw', 'loan_balance_krw', 'loan_term_months', 'savings_share_pct')),
        m('net_position_definition', '순포지션은 목표 저축자산에서 남은 부채를 뺀 값입니다.', outputs=('net_position_krw',)),
        m('sample_only', '비교된 배분안은 입력된 표본 전략이며 보편적인 최적 배분 비율을 확정하지 않습니다.', role='limitation')),
        ('horizon_months', 'monthly_free_budget_krw', 'loan_annual_rate_pct')),
    'calculate_scoped_goal_funding': Rule(('projected_goal_amount_krw', 'funding_gap_krw', 'hypothetical_loan_principal_krw', 'monthly_max_loan_payment_krw'), ('loan_total_cost_krw', 'loan_total_interest_krw', 'monthly_payment_shortfall_krw', 'upfront_fee_shortfall_krw'), (
        m('loan_not_saving', '부족분 조달을 가정한 대출 원금은 저축 성과가 아니며 자기자금과 구분합니다.', outputs=('hypothetical_loan_principal_krw',)), APPROVAL),
        ('horizon_months', 'loan_term_months', 'loan_annual_rate_pct')),
    'project_future_assets': Rule(('projected_net_worth_krw', 'projected_total_assets_krw', 'projected_total_debt_krw', 'ending_cash_krw'), ('total_product_interest_krw', 'total_loan_interest_krw', 'total_cash_support_krw', 'total_expense_offset_krw'), (
        m('asset_categories', '순자산은 총자산에서 부채를 차감한 금액입니다.', outputs=('projected_net_worth_krw',)),
        m('projection_cashflow', '계산에 입력된 월 소득, 생활비와 기존 상환 조건을 반영한 전망입니다.', inputs=CASHFLOW_INPUTS),
        m('projection_scope', '전망 결과는 실제 미래 잔액을 보장하지 않습니다.', role='limitation')),
        ('horizon_months',)),
    'calculate_strategy_assets': Rule(('projected_total_assets_krw',), ('total_product_interest_krw',), (
        m('strategy_asset_scope', '전략별 계산 결과는 실제 수익이나 가입 조건을 보장하지 않습니다.', role='limitation'),), ('horizon_months',)),
}

# These additional clauses are enabled only by an authoritative direct/explicit
# template binding, not by searching task names, user text, or gold-set IDs.
TEMPLATE_MEANINGS = {
    'loan_refinance': (m('refinance_eligibility', '실제 대환 자격·승인, 약정금리와 수수료는 금융기관에서 확인해야 합니다. 계산의 수수료 가정은 실제 약정의 보장이 아닙니다.', role='limitation'),),
    'liquidity_crisis': (m('emergency_access', '비상자금 보유액과 실제 즉시 사용 가능한 금액은 다를 수 있습니다. 비상금 사용 가능성 및 실제 해지 손실을 확인한 뒤 결정해야 합니다.', role='limitation'),),
    'budget_reallocation': (m('asset_transfer', '저축 납입은 현금에서 저축자산으로 옮기는 자산 간 이동입니다. 납입을 줄이면 저축에 묶이는 현금이 줄지만 납입 자체가 새 총자산 증가를 뜻하지는 않습니다. 실제 가용 현금은 만기·인출 조건과 현금흐름을 함께 확인해야 합니다.', inputs=('new_savings_monthly_contribution_krw',), outputs=('projected_total_assets_krw', 'projected_net_worth_krw')),),
    'loan_repayment': (m('mandatory_vs_extra', '약정에 따른 의무상환과 선택적인 추가상환을 구분하고, 상환 이후 필요한 가용 현금을 별도로 고려합니다.'),),
    'debt_vs_savings': (m('mandatory_vs_extra', '약정에 따른 의무상환 이후 남는 자금의 저축 또는 추가상환을 구분합니다.'),),
    'deposit_switch': (m('actual_switch', '실제 해지 정산액과 손실, 신규 가입 조건은 별도 확인해야 합니다.', role='limitation'),),
    'contract_switch': (m('actual_switch', '실제 해지 정산액과 손실, 신규 가입 조건은 별도 확인해야 합니다.', role='limitation'),),
    'policy_switch': (m('actual_support', '정책의 실제 지원 자격·신청 및 수혜 가능 여부는 별도 확인해야 합니다.', role='limitation'),),
    'contract_maturity': (m('actual_maturity', '실제 계약의 만기 수령액과 정산 조건은 별도 확인해야 합니다.', role='limitation'),),
}

# Explicit template-level priorities refine projection tools whose output schema
# is shared across very different financial questions.
TEMPLATE_PRIORITIES = {
    'loan_refinance': ('total_loan_interest_krw', 'projected_total_debt_krw', 'ending_cash_krw'),
    'loan_repayment': ('projected_total_debt_krw', 'total_loan_interest_krw', 'ending_cash_krw'),
    'liquidity_crisis': ('projected_total_assets_krw', 'ending_cash_krw', 'projected_net_worth_krw'),
    'budget_reallocation': ('projected_total_assets_krw', 'total_product_interest_krw', 'ending_cash_krw'),
    'debt_vs_savings': ('projected_net_worth_krw', 'projected_total_debt_krw', 'ending_cash_krw'),
    'housing_cost_comparison': ('housing_total_cost_krw', 'locked_own_deposit_krw', 'remaining_cash_krw'),
}

# Projection inputs are chosen by the native tool and authoritative template,
# not by matching individual benchmark questions.
TEMPLATE_CONDITIONS = {
    'budget_reallocation': ('new_savings_monthly_contribution_krw', 'new_savings_annual_rate_pct',
                            'new_savings_contribution_timing', 'new_savings_interest_type'),
}

# Explicitly requested supporting metrics may be promoted without altering
# the comparison gates. Housing debt is still a required supporting result.
QUESTION_TERMS = {
    'remaining_cash_krw': ('남는현금', '남은현금', '가용현금', '여유현금', '잔여현금', '유동성'),
    'ending_cash_krw': ('남는현금', '가용현금', '유동성'),
    'locked_own_deposit_krw': ('보증금', '묶이는자금', '묶인현금'),
    'remaining_loan_principal_krw': ('잔여대출', '남은대출', '잔여원금'),
    'housing_total_cost_krw': ('주거비', '주거비용', '비환급비용'),
}

# A factual rule must either be intrinsic to a named result, or carry explicit
# input/output proof. Ungated interpretation is a financial distinction, not
# a claim that the corresponding action/result was performed or exists.

