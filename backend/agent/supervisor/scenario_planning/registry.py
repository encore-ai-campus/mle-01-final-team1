"""Economic branching only. No agents, search or task commands in this registry.

Alternatives use independent scopes; complementary objectives share one strategy.
"""
from dataclasses import dataclass

@dataclass(frozen=True)
class Branch:
    id: str
    label: str
    notes: str

@dataclass(frozen=True)
class ScenarioRecipe:
    mode: str
    branches: tuple[Branch, ...] = ()
    checks: tuple[str, ...] = ()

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
DEFAULT=ScenarioRecipe('single')

def scenario_recipe(template_id):return REGISTRY.get(template_id,DEFAULT)
