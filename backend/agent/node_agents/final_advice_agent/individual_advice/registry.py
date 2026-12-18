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
    'lookup': AdviceStrategy('lookup', '조회 요청 항목과 대상 상품·정책을 연결한다. 조회된 자료의 조건, 개인 자격, 실제 적용금리를 구분하고 보장하지 않는다.'),
    'public_rate': AdviceStrategy('public_rate', '서버의 공시 기준과 순서를 유지한다. 서로 다른 공시 옵션의 수익을 동일하게 해석하지 않는다.'),
    'product': AdviceStrategy('product', '자료상 상품 조건과 기간, 개인별 실제 적용 여부, 가정 계산 결과를 분리한다. 자격과 판매 상태를 각각 판단하고 후보 순서를 변경하지 않는다.'),
    'policy': AdviceStrategy('policy', '지원 대상, 모집, 신청, 중복수혜 및 미확인 자격을 구분한다. 최대 지원액을 확정 지급액으로 해석하지 않는다.'),
    'loan': AdviceStrategy('loan', '필요 자금, 예산으로 계산한 감당 가능액, 의무상환 부담, 실제 심사 승인 여부를 구분한다. 필요 자금과 실제 승인 한도는 별개다. 가정 금리·상환액·비용을 승인이나 실제 약정 수수료로 해석하지 않는다.'),
    'combination': AdviceStrategy('combination', '독립적인 결과를 함께 설명하되 중복 혜택, 자금 이중 배정 및 미확인 병행 가능성을 단정하지 않는다.'),
    'calculation': AdviceStrategy('calculation', 'Fund 결과에 해당 입력 조건·기간·가정·단위를 연결한다. 세전/세후, 원금/이자, 순자산/총자산 및 실제 계약과 가정 계산을 구분한다. 현금과 저축 사이의 이동은 새 순자산 증가가 아니다. 비상금은 보유액과 즉시 사용 가능한 금액을 구분한다. 새로운 계산은 하지 않는다.'),
    'goal': AdviceStrategy('goal', '목표 금액·기간·가용 예산·부족액을 구분하고 검증된 실행 계획을 설명한다. 대출을 순저축 성과로 계산하지 않는다.'),
    'contract': AdviceStrategy('contract', '유지·변경·해지의 가정, 계산 환급액, 비용, 유동성의 의미를 분리한다. 해지 환급액 추정과 실제 정산·실행 여부를 구분한다.'),
    'liability': AdviceStrategy('liability', '의무상환과 추가상환을 분리하고, 같은 비교 기간의 잔여부채, 수수료, 이자, 현금 유동성을 각각 설명한다. 자기자금 이동과 실제 순자산 증가를 혼동하지 않는다.'),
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
_GROUPS['contract'] += ('existing_contract_projection', 'multi_contract_reallocation')
_GROUPS['liability'] += ('loan_prepayment_calculation', 'loan_capacity_calculation')
_GROUPS['calculation'] += ('asset_projection', 'savings_plan_comparison', 'housing_cost_comparison')
REGISTRY = {tid: STRATEGIES[group] for group, ids in _GROUPS.items() for tid in ids}
assert len(REGISTRY) == sum(map(len, _GROUPS.values()))

# Template-specific guidance refines the existing strategy, without adding a
# second classifier or changing the established strategy IDs.
_TEMPLATE_GUIDANCE = {
    'existing_contract_projection': '기존 예적금의 만기 추정과 중도해지 정산을 구분한다. 확인된 환급액에서 비용·환수액을 차감한 결과와 원금 대비 손익을 설명한다. 기존 약정금리를 해지율로 대체하거나 실제 수령액을 보장하지 않는다.',
    'loan_prepayment_calculation': '즉시 상환액·수수료·잔여 원금·이자 절감액·순절감액을 구분한다. 기존 및 변경 후 상환 기간을 고려하고 실제 약정 변경이나 조기상환 실행을 주장하지 않는다.',
    'loan_capacity_calculation': '월 상환 예산 기준 감당 가능한 원금과 이론 상한을 분리한다. 만기 원금 상환과 비용을 포함한 가정을 확인하며 금융기관 승인 한도·규제 DSR·실제 금리로 해석하지 않는다.',
    'asset_projection': '기준일·평가 기간·현금흐름·기존 부채·세전/세후 가정을 보존한다. 총자산과 순자산, 가용 현금과 잠긴 자산을 분리한다. 실행 불가능 또는 미확인 전망을 실현 가능한 수익으로 단정하지 않는다.',
    'savings_plan_comparison': '각 저축안의 기간·월 납입액·총 납입원금·이자·만기액을 각각 설명한다. 원금만 계산한 안에 이자나 세후 금액을 만들지 않는다. 기간·원금·과세·복리·납입 시점이 다르면 동일 수익 비교나 전체 순위를 단정하지 않는다.',
    'housing_cost_comparison': '월세와 전세의 비환급 비용, 월 주거비, 묶이는 자기자금, 반환 가정 보증금, 잔여 대출 원금을 분리한다. 보증금 원금을 비용으로 더하지 않는다. 고정금리 만기일시 대출은 가정이고 기회비용 및 미확인 추가비용은 제외된 범위임을 명시한다.',
    'multi_contract_reallocation': '운용안별 유지·해지 대상, 즉시 순환급금, 종료일 계약 가치, 월 필요 납입액, 가용 현금과 비교 자산을 구분한다. 유지 수령액에 포함된 납입 원금을 중복 합산하지 않고, 예산 부족 안은 실행 가능하다고 표현하지 않는다.',
    'goal_debt_allocation': '동일한 의무상환 이후 여유예산으로 비교한 저축·추가상환 표본을 설명한다. 목표 달성액·부족액·잔여부채·순포지션·이자·추가상환 수수료를 분리하고 표본 비율을 최적 비율로 확정하지 않는다.',
    'goal_funding_comparison': '자기자금 분기와 지출 목표 부족분 대출 가정 분기를 구분한다. 대출 원금을 순저축 성과로 합산하지 않는다. 목표 지출 후 월 상환 부족액과 선납 수수료 부족액을 설명한다. 서로 다른 계산 도구의 지표는 동일 비교 기준이 확인되지 않으면 나란히 설명하고 승인이나 전체 우열을 단정하지 않는다.',
}
for _tid, _guidance in _TEMPLATE_GUIDANCE.items():
    _base = REGISTRY[_tid]
    REGISTRY[_tid] = AdviceStrategy(_base.id, _guidance)


def strategy_for(template_id):
    return REGISTRY.get(template_id, STRATEGIES['neutral']) if isinstance(template_id, str) else STRATEGIES['neutral']
