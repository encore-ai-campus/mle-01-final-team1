"""Supervisor v0.6 template IDs mapped to reusable advice strategies.

This registry never classifies a question. Unknown IDs use a neutral strategy.
The instructions are guidance, not a source of financial facts.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class AdviceStrategy:
    id: str
    guidance: str


STRATEGIES = {
    'explanation': AdviceStrategy('explanation', '질문에 직접 답하고 검증된 정보와 일반 개념을 구분한다.'),
    'lookup': AdviceStrategy('lookup', '조회 요청 항목 및 공개 조건만 설명한다. 개인 가입이나 실제 적용금리를 보장하지 않는다.'),
    'public_rate': AdviceStrategy('public_rate', '서버의 공시 기준과 순서를 유지한다. 서로 다른 공시 옵션의 수익을 동일하게 해석하지 않는다.'),
    'product': AdviceStrategy('product', '확인된 상품의 조건, 기간, 실제 적용 여부 및 계산 결과를 설명한다. 후보 순서를 변경하지 않는다.'),
    'policy': AdviceStrategy('policy', '지원 대상, 모집, 신청, 중복수혜 및 미확인 자격을 구분한다. 최대 지원액을 확정 지급액으로 해석하지 않는다.'),
    'loan': AdviceStrategy('loan', '대출 가능 여부, 필요액, 비용 및 상환 부담을 분리한다. 승인이나 확정 금리를 보장하지 않는다.'),
    'combination': AdviceStrategy('combination', '독립적인 결과를 함께 설명하되 중복 혜택, 자금 이중 배정 및 미확인 병행 가능성을 단정하지 않는다.'),
    'calculation': AdviceStrategy('calculation', 'Fund의 결과, 입력 조건, 가정과 단위를 보존한다. 새로운 계산을 하지 않는다.'),
    'goal': AdviceStrategy('goal', '목표 금액·기간·가용 예산·부족액을 구분하고 검증된 실행 계획을 설명한다. 대출을 순저축 성과로 계산하지 않는다.'),
    'contract': AdviceStrategy('contract', '기존 계약 유지, 변경 및 해지의 가정, 비용, 유동성을 분리한다. 실제 계약 변경을 보장하지 않는다.'),
    'liability': AdviceStrategy('liability', '의무상환, 잔여부채, 수수료, 이자 및 유동성을 분리하여 설명한다.'),
    'control': AdviceStrategy('control', '확인된 승인·저장 결과만 설명한다. 실제 저장 또는 실행을 주장하지 않는다.'),
    'neutral': AdviceStrategy('neutral', '확정된 템플릿 매핑이 없는 경우 해당 작업의 검증 결과만 독립적으로 설명한다.'),
}
_GROUPS = {
    'explanation': ('general', 'context_correction'),
    'lookup': ('product_facts_lookup', 'policy_facts_lookup', 'product_lookup', 'policy_lookup', 'product_search', 'institution_products', 'policy_search', 'info_compare'),
    'public_rate': ('public_rate', 'fixed_rate_comparison'),
    'product': ('saving_recommendation', 'deposit_allocation', 'product_eligibility', 'product_based_calculation'),
    'policy': ('policy_eligibility', 'policy_portfolio', 'policy_benefit_projection'),
    'loan': ('loan_eligibility',),
    'combination': ('product_policy_combination', 'maintain_and_add'),
    'calculation': ('simple_calculation', 'savings_principal', 'deposit_allocation_calculation', 'loan_payment_calculation', 'cashflow_calculation', 'net_worth_calculation', 'debt_burden_calculation', 'housing_gap_calculation', 'goal_gap_calculation'),
    'goal': ('financial_goal', 'multi_goal_planning', 'goal_debt_allocation', 'goal_funding_comparison', 'savings_capacity_planning'),
    'contract': ('contract_switch', 'deposit_switch', 'policy_switch', 'contract_maturity', 'liquidity_crisis', 'budget_reallocation'),
    'liability': ('loan_repayment', 'loan_refinance', 'debt_vs_savings'),
    'control': ('profile_update',),
    'neutral': ('custom',),
}
REGISTRY = {tid: STRATEGIES[group] for group, ids in _GROUPS.items() for tid in ids}
assert len(REGISTRY) == sum(map(len, _GROUPS.values()))


def strategy_for(template_id):
    return REGISTRY.get(template_id, STRATEGIES['neutral']) if isinstance(template_id, str) else STRATEGIES['neutral']
