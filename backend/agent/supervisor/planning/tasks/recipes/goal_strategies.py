"""Branch-level goal strategy drafts using the existing specialist command builder.

The typed allocation and horizon are *assumptions*. No projected amount or
new loan is fabricated. These recipes are not an execution authorization.
"""
from agent.supervisor.planning.scenarios.registry import draft_only


def _basis(v):
    fields = (("target_amount_krw", "목표 금액"), ("initial_savings_krw", "목표 초기자금"),
              ("monthly_budget_krw", "월 여유예산"), ("horizon_months", "비교 기간"),
              ("loan_balance_krw", "기존 대출 잔여원금"), ("loan_rate_pct", "기존 대출 약정금리"))
    return "; ".join(f"{label}: {v(key) if v(key) is not None else '미확인'}" for key,label in fields)


def recipe_goal_strategy(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    assert draft_only(tid)
    b.extra['execution_blocker'] = 'SCENARIO_AMOUNT_BINDING_NOT_VERIFIED'
    b.extra['branch_template_ids'] = {}
    basis = _basis(v)
    common = basis + '. 모든 분기 동일 기한·초기자금·의무지출 후 월 여유예산 기준; 실제 변경/가입/대출 실행 없음.'
    for branch in b.scenarios:
        sid=branch['id']; alloc=branch['assumptions'].get('allocation_pct')
        if tid == 'goal_debt_allocation':
            share=alloc['savings']; deps=[]; templates=['financial_goal','loan_repayment']
            if share:
                deps.append(b.product(sid+'_saving','savings',h,1,sid,objective=
                    f'{common} 이 분기의 저축 예산 비중 {share}%에 적합한 적금 조건 확인. 정확한 배정액은 검증된 분기 입력 필요.'))
                templates.append('saving_recommendation')
            b.fund(sid+'_projection', f'{common} 월 여유예산 저축 {share}%, 추가상환 {100-share}% 비교용 가정. '
                   '기존 의무상환을 유지하고 추가상환 가능 조건 및 수수료 확인. 저축 목표 달성·잔여부채·순자산·이자·유동성을 각각 계산. '
                   '부채 완제 후 재배정은 별도 가정으로 공개. 상품 미확인 또는 계약조건 부족 시 확정 비교 금지.',deps,sid)
        else:
            saving=b.product(sid+'_saving','savings',h,1,sid,objective=
                common+' 자기자금 목표에 맞는 저축 조건 확인. 대출금을 저축 원금에 합산하지 않음.')
            gap=b.fund(sid+'_gap',common+' 지출일까지 마련할 자기자금과 지출 목적 부족액 계산. '
                       '공시 조건, 실제 가용예산, 납입 한도와 세금 분리.',(saving,),sid)
            templates=['financial_goal','saving_recommendation']
            if sid=='loan_gap':
                loan=b.product(sid+'_loan','loan',None,1,sid,objective=
                    common+' 같은 분기의 확인된 양(+)의 부족액에 한해 대출 후보 검토. '
                    '부족액이 없으면 실행하지 않음. 실제 자격/상환 부담/수수료 확인.',deps=(gap,))
                b.fund(sid+'_cashflow',common+' 확인된 부족액 대출 조달과 실제 상환가능성·총비용·잔여부채 계산. '
                       '대출금은 순저축/순자산 증가로 계산 금지. 저축 예산과 상환 예산 중복 금지.',(gap,loan),sid)
                templates.append('loan_eligibility')
                b.extra.setdefault('conditional_tasks',{})[loan]={'depends_on':gap,'condition':'verified_positive_funding_gap','runtime_verified':False}
        b.extra['branch_template_ids'][sid]=templates
