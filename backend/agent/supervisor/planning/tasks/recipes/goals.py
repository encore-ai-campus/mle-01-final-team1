"""Financial node command recipes: goals."""
from agent.supervisor.planning.allocation import allocate_goals

def _goal_scope(row):
    # Fund receives the goal's own inputs as text, not the server's planning dict:
    # the allocation sizes the search; Fund recomputes and owns the calculation.
    return (f'{row["label"]}: 목표 {row["target_krw"]}원, {row["term_months"]}개월, '
            f'초기자금 배정 {row["initial_allocated_krw"]}원, 고정 월납입 {row["base_fixed_krw"]}원')


def recipe_multi_goal_planning(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    gs=v('goals') or [];allocation=allocate_goals(gs,v('monthly_budget_krw'),v('initial_savings_krw'))
    b.extra['goal_allocation']=allocation
    if allocation:
        for row in allocation['goals']:
            gid=row['goal_id'];a=row['base_fixed_krw'];t=row['term_months']
            if a>0:
                # Per-goal searches and independent candidate calculations, no economic branch IDs.
                s=b.product(gid+'_search','savings',t,limit=1,objective=f'{row["label"]} 전용; 고정 월납입 {a}원, {t}개월. 다른 목표와 자금 혼용 금지.')
                b.fund(gid+'_fund',f'배정 후보 및 독립 목표 원금/만기금 확인 ({_goal_scope(row)}). 추가저축은 별도 계좌.',(s,),source=s)
            else:b.fund(gid+'_fund',f'상품 신규가입 없이 초기자금 또는 별도 저축으로 목표 검토 ({_goal_scope(row)}).')
    b.checks+=['목표별 기한·금액 독립','매월 전체 납입 예산 검증','만기된 여행/소비 목표를 타 목표에 중복 합산 금지']
    if not allocation:b.extra['control_action']='wait_for_goal_inputs'


def recipe_financial_goal(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    from agent.supervisor.context.requirements import goal_mode
    mode=goal_mode(question)
    if mode=='interest_unverified':
        b.extra['execution_blocker']='GOAL_INTEREST_INPUT_CONTRACT_NOT_VERIFIED'
        return
    if mode=='period':
        if any(v(k) is None for k in ('target_amount_krw','initial_savings_krw','monthly_contribution_krw','max_months')):
            b.extra['execution_blocker']='GOAL_PERIOD_INPUTS_REQUIRED'
            return
        b.fund('goal_plan',f'이자 미반영 목표 {v("target_amount_krw")}원, 초기 목표자금 {v("initial_savings_krw")}원, 월 납입 {v("monthly_contribution_krw")}원, 검토 상한 {v("max_months")}개월. solve_goal_period로 목표 달성 필요 기간을 계산하고 상한 초과 여부를 명시. 확인되지 않은 지원금은 합산하지 않음.')
        return
    if mode=='feasibility':
        if any(v(k) is None for k in ('target_amount_krw','initial_savings_krw','monthly_contribution_krw','horizon_months')):
            b.extra['execution_blocker']='GOAL_FEASIBILITY_INPUTS_REQUIRED'
            return
        b.fund('goal_plan',f'이자 미반영 목표 {v("target_amount_krw")}원, 초기 목표자금 {v("initial_savings_krw")}원, 월 납입 {v("monthly_contribution_krw")}원, {h}개월. calculate_goal_amount로 목표 달성 여부와 부족액을 검토. 미확인 지원금은 합산하지 않음.')
        return
    budget=v('monthly_budget_krw')
    budget_instruction=(f' 검증된 월 가용예산 {budget}원과 필요한 월 납입액 비교.' if budget is not None else ' 월 가용예산 미확인: 필요 납입액만 계산하고 실제 달성 가능성 확정 금지.')
    b.fund('goal_plan',f'목표 {v("target_amount_krw")}원, 초기 {v("initial_savings_krw")}원, {h}개월에 필요한 월 납입액 계산.'+budget_instruction)

