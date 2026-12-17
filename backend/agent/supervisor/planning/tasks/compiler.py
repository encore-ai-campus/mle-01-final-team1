"""Compile a registered recipe to a validated task DAG."""
from agent.supervisor.planning.tasks.commands import Builder, value
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.tasks.flows import flow_view
from agent.supervisor.planning.scenarios.compiler import compile_scenarios
from agent.supervisor.planning.tasks.recipes.control import recipe_general, recipe_public_rate
from agent.supervisor.planning.tasks.recipes.savings import (
    recipe_saving_recommendation, recipe_loan_eligibility, recipe_policy_eligibility,
    recipe_maintain_and_add, recipe_product_eligibility, recipe_savings_capacity_planning,
)
from agent.supervisor.planning.tasks.recipes.contracts import recipe_contract_switch, recipe_loan_repayment
from agent.supervisor.planning.tasks.recipes.goals import recipe_multi_goal_planning, recipe_financial_goal
from agent.supervisor.planning.tasks.recipes.goal_strategies import recipe_goal_strategy
from agent.supervisor.planning.scenarios.registry import scenario_recipe
from agent.supervisor.planning.scenarios.advice_flow import describe_advice_flow
from agent.supervisor.planning.tasks.recipes.calculations import (
    recipe_calculation, recipe_product_based_calculation, recipe_policy_benefit_projection,
)
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
from agent.supervisor.planning.tasks.recipes.lookups import recipe_lookup
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS
from agent.supervisor.planning.tasks.recipes.info import recipe_info
from agent.supervisor.planning.tasks.info_catalog import INFO

from agent.supervisor.planning.tasks.coverage import MODES, STRATEGY_CANDIDATES, recipe as coverage_recipe, scenario_preview

RECIPES = {
    'general': recipe_general,
    'context_correction': recipe_general,
    'profile_update': recipe_general,
    'custom': recipe_general,
    'public_rate': recipe_public_rate,
    'saving_recommendation': recipe_saving_recommendation,
    'savings_capacity_planning': recipe_savings_capacity_planning,
    'deposit_allocation': recipe_saving_recommendation,
    'product_policy_combination': recipe_saving_recommendation,
    'product_eligibility': recipe_product_eligibility,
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
    'goal_debt_allocation': recipe_goal_strategy,
    'goal_funding_comparison': recipe_goal_strategy,
    'product_based_calculation': recipe_product_based_calculation,
    'policy_benefit_projection': recipe_policy_benefit_projection,
    **{k:recipe_calculation for k in CALCULATIONS},
    **{k:recipe_lookup for k in LOOKUPS},
    **{k:recipe_info for k in INFO},
    **{k:coverage_recipe for k in MODES},
    **{k:scenario_preview for k in STRATEGY_CANDIDATES},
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
    b.extra['scenario_execution_policy']=scenario_recipe(tid).execution_policy
    from agent.supervisor.planning.scoped_execution import SUPPORTED, STRATEGIES
    if tid in SUPPORTED:
        # Legacy preview is descriptive, not a publication route. The strict
        # runtime uses compile_jobs and the authenticated scoped manifest.
        b.extra['runtime_compiler'] = 'scoped_execution_v1'
        if tid in STRATEGIES:
            b.extra['scenario_execution_policy'] = 'scoped_validated'
    b.checks.extend(['검증 근거/사용자 진술/가정 구분','가입·신청 가능성과 최고금리 보장 금지','동일 자금 중복 사용 금지','프로필 영속 변경은 별도 승인'])
    RECIPES[tid](b,tid,question,facts,v,term,h,amount,name,monthly,context,ctext)
    result=b.result()
    result['advice_flow']=describe_advice_flow(result['scenario_state'],result['execution_plan'])
    return {**result, "control_flow": flow_view(tid)}
