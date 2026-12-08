"""Compile a registered recipe to a validated task DAG."""
from .commands import Builder, value
from .registry import REGISTRY
from .flows import flow_view
from ..scenario_planning.compiler import compile_scenarios
from .recipes.control import recipe_general, recipe_public_rate
from .recipes.savings import recipe_saving_recommendation, recipe_loan_eligibility, recipe_policy_eligibility, recipe_maintain_and_add
from .recipes.contracts import recipe_contract_switch, recipe_loan_repayment
from .recipes.goals import recipe_multi_goal_planning, recipe_financial_goal
from .recipes.calculations import recipe_calculation
from .calculation_catalog import CALCULATIONS
from .recipes.lookups import recipe_lookup
from .lookup_catalog import LOOKUPS
from .recipes.info import recipe_info
from .info_catalog import INFO

RECIPES = {
    'general': recipe_general,
    'context_correction': recipe_general,
    'profile_update': recipe_general,
    'custom': recipe_general,
    'public_rate': recipe_public_rate,
    'saving_recommendation': recipe_saving_recommendation,
    'deposit_allocation': recipe_saving_recommendation,
    'product_policy_combination': recipe_saving_recommendation,
    'loan_eligibility': recipe_loan_eligibility,
    'policy_eligibility': recipe_policy_eligibility,
    'policy_portfolio': recipe_policy_eligibility,
    'multi_goal_planning': recipe_multi_goal_planning,
    'maintain_and_add': recipe_maintain_and_add,
    'contract_switch': recipe_contract_switch,
    'deposit_switch': recipe_contract_switch,
    'policy_switch': recipe_contract_switch,
    'loan_repayment': recipe_loan_repayment,
    'loan_refinance': recipe_loan_repayment,
    'debt_vs_savings': recipe_loan_repayment,
    'liquidity_crisis': recipe_loan_repayment,
    'contract_maturity': recipe_loan_repayment,
    'budget_reallocation': recipe_loan_repayment,
    'financial_goal': recipe_financial_goal,
    **{k:recipe_calculation for k in CALCULATIONS},
    **{k:recipe_lookup for k in LOOKUPS},
    **{k:recipe_info for k in INFO},
}
assert set(RECIPES)==set(REGISTRY)

def compile_template(tid,question,facts):
    b=Builder();v=lambda k,default=None:value(facts,k,default)
    term=v('term_months');h=v('horizon_months');amount=v('monthly_contribution_krw');name=v('contract_name');monthly=v('contract_monthly_krw')
    context='사용자가 명시한 금액과 기간만 사용. 미확인 조건은 조건부 표시.'
    # Include only relevant, typed facts in task instructions. Never read raw memory as authority.
    contract_data={k:v(k) for k in ('contract_name','contract_principal_krw','contract_term_months','contract_elapsed_months','contract_monthly_krw','contract_rate_pct') if v(k) is not None}
    ctext='기존 계약(사용자 진술 또는 확인된 스냅샷): '+str(contract_data)+'. 실제 약정과 공시 구분.'
    b.scenarios,branch_checks,branch_mode=compile_scenarios(tid,facts,ctext)
    b.checks.extend(branch_checks)
    b.extra['scenario_mode']=branch_mode
    b.checks.extend(['검증 근거/사용자 진술/가정 구분','가입·신청 가능성과 최고금리 보장 금지','동일 자금 중복 사용 금지','프로필 영속 변경은 별도 승인'])
    RECIPES[tid](b,tid,question,facts,v,term,h,amount,name,monthly,context,ctext)
    return {**b.result(), "control_flow": flow_view(tid)}
