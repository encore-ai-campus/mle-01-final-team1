"""Economic branching only. No agents, search or task commands in this registry.

Alternatives use independent scopes; complementary objectives share one strategy.
"""
from dataclasses import dataclass, replace
from agent.supervisor.planning.tasks.coverage import STRATEGY_CANDIDATES

@dataclass(frozen=True)
class Branch:
    id: str
    label: str
    notes: str
    allocation_pct: tuple[tuple[str, int], ...] = ()

@dataclass(frozen=True)
class ScenarioRecipe:
    mode: str
    branches: tuple[Branch, ...] = ()
    checks: tuple[str, ...] = ()
    # New allocation strategies require an independently verified Dispatcher/Fund binding.
    execution_policy: str = "native_validated"

SAME = ('동일 비교 시점·투입금·과세 기준', '시나리오별 독립 실행; 종합 전 결과 혼용 금지')

def pair(a, b, checks=()):
    return ScenarioRecipe('strategy_compare', (Branch(*a), Branch(*b)), SAME+tuple(checks))

REGISTRY = {
    'contract_switch': pair(('keep','기존 계약 유지','비교시점까지 기존 계약 유지'), ('switch','해지 후 재운용','해지 환급금과 미래 월납입금 분리 재운용'), ('실제 해지 실행 없음', '기존 약정금리를 해지율로 대체 금지')),
    'deposit_switch': pair(('keep','기존 계약 유지','만기 이후 현금 가정 명시'), ('switch','해지 후 재운용','환급금을 동일 기간 재예치')),
    'policy_switch': pair(('keep','기존 계약 유지','기존 조건 보호'), ('switch','정책금융상품으로 전환','정책 자격·중복·기여금 손실 확인')),
    'loan_repayment': pair(('baseline','기존 상환 유지','기존 상환 일정 유지'), ('alternative','조기상환','상환수수료·잔여 현금 포함')),
    'loan_refinance': pair(('baseline','기존 대출 유지','기존 조건 유지'), ('alternative','대환 대출','실효 금리와 수수료 검증')),
    'debt_vs_savings': pair(('baseline','저축 우선','동일 가용 예산'), ('alternative','부채 상환 우선','동일 가용 예산')),
    'liquidity_crisis': pair(('baseline','가용 현금 사용','비상금 영향 확인'), ('alternative','기존 계약 해지 등 자금 마련','해지 조건 확인')),
    'contract_maturity': pair(('baseline','만기 후 유동자금 보관','만기 후 현금 보관'), ('alternative','만기 후 재예치','재예치 기간과 한도 확인')),
    'budget_reallocation': pair(('baseline','기존 계약 유지','현 예산 검증'), ('alternative','허용 범위 내 납입·예산 조정','실제 변경 없음')),
    'fixed_rate_comparison': pair(('rate_a','금리 A','사용자가 지정한 첫 번째 금리'), ('rate_b','금리 B','사용자가 지정한 두 번째 금리'), ('동일 이자방식 및 납입시점 가정','상품 추천이나 실제 적용금리 아님')),
    'multi_goal_planning': ScenarioRecipe('roadmap',checks=('목표별 자금·기한 분리','공통 예산 중복 배정 금지')),
    'financial_goal': ScenarioRecipe('roadmap'),
    'product_policy_combination': ScenarioRecipe('complementary',checks=('상품과 정책은 경쟁 대안이 아님',)),
    'maintain_and_add': ScenarioRecipe('complementary',checks=('기존 계약 보호','신규 예산 독립')),
}
# Sample points are hypothetical alternatives, not optimized recommendations.
# No user financial amount, interest rate, loan approval, or product is invented.
ALLOCATION_BRANCHES = tuple(
    Branch(sid, label, "의무 상환 및 생활비 이후 동일한 월 여유예산 배분. 실제 계약 변경 없음. 비교용 가정이며 최적 비중 아님.",
           (("savings", share), ("extra_debt_repayment", 100-share)))
    for sid, label, share in (("saving_first", "저축 우선", 100), ("balanced", "저축·추가상환 병행", 50), ("repay_first", "추가상환 우선", 0))
)
REGISTRY.update({
    'goal_debt_allocation': ScenarioRecipe('strategy_compare', ALLOCATION_BRANCHES, SAME+(
        '기존 의무상환은 모든 분기에서 계속 수행; 월 여유예산만 배분',
        '순저축 목표, 잔여부채, 순자산, 이자·수수료, 목표 부족액을 구분',
        '상환 완료 후 남는 예산 처리와 납입한도 명시',
        '비율은 비교용 표본; 사용자 명시 비율·금지 조건을 덮어쓰지 않음',
    ), 'scoped_validated'),
    'goal_funding_comparison': ScenarioRecipe('strategy_compare', (
        Branch('self_funded', '자기자금·저축으로 마련', '실제 지출 목적의 목표. 신규 대출 없이 확보 가능한 자금과 부족액 비교.'),
        Branch('loan_gap', '자기자금 + 부족분 조달', '실제 지출에 필요한 확인된 부족액만 신규 대출 후보로 검토. 순저축액으로 대출금 합산 금지.'),
    ), SAME+('지출 목적과 순저축 목표 구분', '대출 상환액·이자·수수료를 월 예산 및 평가에 반영',
             '부족액이 없으면 신규 대출 검색 불필요; 미확인 대출 가능 여부 보장 금지'), 'scoped_validated'),
})
# Candidate strategy identities are selectable but never publish a DAG until
# the existing scoped Dispatcher and Final Advice contracts are verified.
REGISTRY.update({tid: ScenarioRecipe('strategy_compare', tuple(
    Branch(sid, label, '사용자가 명시한 별도 대안 입력으로 독립 계산')
    for sid, label in zip(spec[1], {'savings_plan_comparison': ('저축안 A', '저축안 B'), 'housing_cost_comparison': ('월세 유지', '전세 전환'), 'multi_contract_reallocation': ('운용안 A', '운용안 B')}[tid])),
    SAME + ('범위별 입력을 검증한 후 계산',), 'scoped_validated')
    for tid, spec in STRATEGY_CANDIDATES.items()})
# Defined and selectable, but the contract behind the comparison cannot be bound
# to verified terms yet. They are refused before any input is asked for, with the
# nearest request the service can carry out.
UNBOUND_ALTERNATIVES = {
    'deposit_switch': '새로 예치할 금액과 기간을 알려주시면 예금 후보와 조건별 만기 금액을 확인해 드릴 수 있어요.',
    'policy_switch': '가입 자격이 맞는 정책형 상품을 찾아 드리거나, 새 적금의 월 납입액과 기간으로 후보를 비교해 드릴 수 있어요.',
    'contract_maturity': '만기에 받을 금액과 다시 맡길 기간을 알려주시면 예금 후보와 조건별 만기 금액을 확인해 드릴 수 있어요.',
}
REGISTRY.update({tid: replace(REGISTRY[tid], execution_policy='binding_required') for tid in UNBOUND_ALTERNATIVES})
DEFAULT=ScenarioRecipe('single')

def scenario_recipe(template_id):return REGISTRY.get(template_id,DEFAULT)


def is_strategy(template_id):
    return scenario_recipe(template_id).mode == 'strategy_compare'


def strategy_ids():
    return frozenset(tid for tid, recipe in REGISTRY.items() if recipe.mode == 'strategy_compare')


def draft_only(template_id):
    return scenario_recipe(template_id).execution_policy == 'guidance_only'


def binding_required(template_id):
    """No verified contract binding exists, so the comparison never runs."""
    return scenario_recipe(template_id).execution_policy == 'binding_required'
