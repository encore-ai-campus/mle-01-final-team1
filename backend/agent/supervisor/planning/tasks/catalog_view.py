"""Readable template catalogue generated from the same actual compiler.

Examples are synthetic plan fixtures. Nothing in this file authorizes runtime
promotion, supplies a user's facts, or queries a financial institution.
"""
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS
from agent.supervisor.planning.tasks.info_catalog import INFO
from agent.supervisor.planning.scenarios.registry import scenario_recipe

EXAMPLES={
 'general':'예금과 적금의 차이가 뭐야?',
 'existing_contract_projection':'납입 원금 100만원, 비용 차감 전 확정 해지 정산금 105만원, 수수료 1만원, 환수금 0원이면 실제 계산상 받을 돈은?',
 'loan_prepayment_calculation':'잔여 원금 1000만원, 연 5% 고정금리, 잔여 24개월 원리금균등 대출을 100만원 조기상환하고 수수료 1만원, 상환 후 24개월이면 절감 이자는?',
 'loan_capacity_calculation':'월 상환 예산 50만원, 연 4% 고정금리, 24개월 원리금균등, 계산 상한 3000만원일 때 감당할 수 있는 원금은?',
 'asset_projection':'총자산 1200만원, 가용자산 800만원, 부채 및 월상환액 0원, 월 실수령액 250만원, 생활비 150만원, 기존 월 저축 20만원, 세후 기준, 다른 자산 가격 일정 가정에 동의. 2년 후 자산은?',
 'savings_plan_comparison':'월 50만원 12개월 적금과 24개월 적금의 수령액을 비교해줘.',
 'housing_cost_comparison':'월세 유지와 전세 전환 비용을 비교해줘.',
 'multi_contract_reallocation':'보유 예금 A와 적금 B의 서로 다른 운용안 두 가지를 비교해줘.',
 'public_rate':'금리 높은 적금 3개 추천해줘',
 'saving_recommendation':'매달 30만원씩 1년 동안 저축하고 싶어. 적금 추천해줘.',
 'deposit_allocation':'보유자금 1000만원, 비상금 300만원, 1년 동안 예치할 계획이야. 예금 추천해줘.',
 'loan_eligibility':'전세보증금 1억원이고 자기자금 4000만원이야. 전세 대출 추천해줘.',
 'policy_eligibility':'나에게 맞는 청년 지원정책 알려줘.',
 'product_policy_combination':'매달 30만원씩 1년 동안 저축하고 싶은데 적금과 청년 지원정책 함께 추천해줘.',
 'context_correction':'아까 그 정책 지원금과 적금 만기금은 같은 돈이야?',
 'multi_goal_planning':'매달 최대 100만원까지 저축할 수 있어. 모아둔 돈은 없어. 1년 뒤 여행자금 300만원, 2년 뒤 독립자금 2000만원을 모으고 싶어.',
 'maintain_and_add':'기존 가상 정기적금에 월 30만원씩 납입하고 있어. 그대로 유지하고 추가로 매달 20만원 더 저축할 수 있어.',
 'contract_switch':'기존 가상 정기적금을 해지하고 갈아탈지 앞으로 1년 동안 유지할지 비교해줘.',
 'deposit_switch':'기존 가상 정기예금을 유지할지 해지 후 다시 예치할지 비교해줘.',
 'policy_switch':'기존 적금을 정책금융상품으로 전환할지 비교해줘.',
 'loan_repayment':'남은 대출 원금 1000만원인데 여유자금 300만원으로 조기상환할까?',
 'loan_refinance':'대출잔액 1000만원인데 대환 대출이 나을까?',
 'debt_vs_savings':'매달 50만원까지 저축 가능해. 부채 상환과 적금 중 무엇이 나을까?',
 'financial_goal':'목표금액 1000만원을 2년 안에 모으고 싶어.',
 'goal_debt_allocation':'목표금액 1000만원을 2년 안에 모으면서 기존 대출 추가상환과 적금의 배분을 비교해줘.',
 'goal_funding_comparison':'2년 뒤 실제로 지출할 비용 1000만원을 저축과 부족분 대출로 마련하는 전략을 비교해줘.',
 'liquidity_crisis':'급하게 300만원이 필요해. 현금과 계약 해지 중 뭘 할까?',
 'contract_maturity':'기존 가상 정기예금 만기 후 재운용할 방법 알려줘.',
 'budget_reallocation':'소득이 줄어서 기존 적금과 월 예산을 재배분하고 싶어.',
 'policy_portfolio':'받을 수 있는 여러 청년 지원정책과 중복수혜 조건 확인해줘.',
 'profile_update':'세후 월급 300만원으로 프로필을 수정해줘.',
 'custom':'상황에 따라 예금, 부채, 목표 등 전체 전략을 다시 검토하고 싶어.',
 'product_eligibility':'가상 정기적금에 제 조건으로 가입할 수 있어?',
 'product_based_calculation':'가상 정기적금에 매달 50만원씩 2년 동안 납입하면 실제 상품 조건으로 만기금이 얼마야?',
 'policy_benefit_projection':'가상 청년 지원사업의 혜택을 받으면 저축 목표 달성에 얼마나 도움이 돼?',
 'savings_capacity_planning':'월 실수령액 300만원, 월 생활비 150만원, 월 대출상환액 30만원이야. 저축 여력을 계산하고 적금도 추천해줘.',
 **{k:v.example for k,v in CALCULATIONS.items()},
 **{k:v.example for k,v in LOOKUPS.items()},
 **{k:v.example for k,v in INFO.items()},
}
assert set(EXAMPLES)==set(REGISTRY)
# Sample data only: fill unmentioned required fields for the catalogue, not the
# planner. These are not production defaults and never participate in routing.
SAMPLE_VALUES={'monthly_contribution_krw':300000,'term_months':12,'deposit_total_krw':10000000,'emergency_reserve_krw':3000000,
 'jeonse_deposit_krw':100000000,'own_funds_krw':40000000,'loan_amount_krw':60000000,'monthly_budget_krw':1000000,'initial_savings_krw':0,
 'goals':[{'label':'여행','amount_krw':3000000,'term_months':12},{'label':'독립','amount_krw':20000000,'term_months':24}],
 'contract_name':'가상 정기적금','contract_principal_krw':3600000,'contract_term_months':24,'contract_elapsed_months':12,'contract_monthly_krw':300000,'contract_rate_pct':4.2,
 'horizon_months':12,'additional_monthly_krw':200000,'new_term_months':12,'loan_balance_krw':10000000,'repayment_budget_krw':3000000,'target_amount_krw':10000000}

# Typed catalogue-only fixtures for explicit targets and upstream dependencies.
# These are hypothetical demonstration inputs, never production defaults or a
# substitute for authenticated candidate lookup / specialist verification.
SAMPLE_TEMPLATE_VALUES = {
    'product_eligibility': {
        'resolved_targets': [{'kind': 'product_name', 'name': '가상 정기적금'}],
        'target_reference_status': 'explicit',
    },
    'product_based_calculation': {
        'resolved_targets': [{'kind': 'product_name', 'name': '가상 정기적금'}],
        'target_reference_status': 'explicit',
        'calculation_amount_krw': 500000,
        'term_months': 24,
    },
    'policy_benefit_projection': {
        'resolved_targets': [{'kind': 'policy_name', 'name': '가상 청년 지원사업'}],
        'target_reference_status': 'explicit',
    },
    'savings_capacity_planning': {
        'financial_profile.monthly_net_income_krw': 3000000,
        'financial_profile.monthly_living_expenses_krw': 1500000,
        'financial_profile.monthly_debt_payment_krw': 300000,
        'recommend_savings': True,
    },
}


def describe(tid):
    from agent.supervisor.planning.engine import PlanningEngine
    from agent.supervisor.context.intake import extract,fact
    from agent.supervisor.context.requirements import requirements
    question=EXAMPLES[tid];template=REGISTRY[tid];provided=extract(question,tid)
    sample = {key: fact(value, 'catalogue demonstration fixture', 'fixture')
              for key, value in SAMPLE_TEMPLATE_VALUES.get(tid, {}).items()
              if key not in provided}
    for req in requirements(tid,question):
        if req.source=='user' and req.required and req.field not in provided and req.field not in sample and req.field in SAMPLE_VALUES:sample[req.field]=fact(SAMPLE_VALUES[req.field],'catalogue demonstration fixture','fixture')
    # Switch fixtures always use a clear hypothetical product name; actual runtime
    # separately verifies existing contract identity and baseline.
    if tid=='deposit_switch' and 'contract_name' in sample:sample['contract_name']=fact('가상 정기예금','catalogue demonstration fixture','fixture')
    result,_=PlanningEngine.from_fixture().run(question,template_id=tid,seed_facts=sample)
    scenario=scenario_recipe(tid)
    return {'template_id':tid,'title':template.title,'example':question,'sample_fixture_fields':list(sample),
        'mode':result['control_flow']['runtime_mode'],'scenario_recipe':{'mode':scenario.mode,'branches':[{'id':b.id,'label':b.label,'notes':b.notes} for b in scenario.branches],'checks':list(scenario.checks)},
        'profile_reads':list(template.reads),'memory_required':template.memory,'requirements':result['requirements'],
        'scenario_state':result['scenario_state'],'node_commands':result['node_commands'],'node_connections':result['node_connections'],'waves':result['waves'],
        'control_flow':result['control_flow'],'calculation_contract':result.get('calculation_contract'),'control_action':result.get('control_action'),
        'scenario_composition':result.get('scenario_composition'),'branch_work_manifest':result.get('branch_work_manifest',{}),
        'advice_flow':result.get('advice_flow'),'scenario_execution_policy':result.get('scenario_execution_policy'),'execution_blocker':result.get('execution_blocker'),'status':result['status'],'direct_template_match':result.get('direct_template_match'),'note':'예시 기반 명령 미리보기. 운영 승격은 별도 게이트와 실제 계약 검증 필요.'}


def all_templates():return [describe(tid) for tid in REGISTRY]
