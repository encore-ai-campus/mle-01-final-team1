def allocate_goals(goals,budget,initial):
    """Principal-only feasible schedule, fixed base tranches plus distinct top-ups.

    Allocate initial assets once, then prioritize earlier deadlines. Reserve the
    earliest goal's level monthly amount before a later goal. Do not double-count
    a spent goal or assume investment returns. An infeasible deadline is explicit.
    """
    if not goals or type(budget) is not int or budget<0 or type(initial) is not int or initial<0:return None
    horizon=max(g['term_months'] for g in goals);capacity=[budget]*horizon;available=initial;rows=[]
    ordered=sorted(enumerate(goals),key=lambda p:(p[1]['term_months'],p[0]))
    for idx,g in ordered:
        term=g['term_months'];target=g['amount_krw'];seed=min(available,target);available-=seed
        due=target-seed
        # Allocate a conservative level tranche; remaining capacity can be used
        # after earlier goals mature, without changing the level contract.
        level=min(min(capacity[:term]),(due+term-1)//term);payments=[level]*term
        for m in range(term):capacity[m]-=level
        left=max(0,due-sum(payments))
        for m in range(term):
            extra=min(left,capacity[m]);payments[m]+=extra;capacity[m]-=extra;left-=extra
        total=seed+sum(payments);tranches=[]
        start=0
        for m in range(1,term+1):
            if m==term or payments[m]!=payments[start]:
                tranches.append({'from_month':start+1,'to_month':m,'monthly_total_krw':payments[start],'base_fixed_krw':level,'separate_topup_krw':payments[start]-level});start=m
        rows.append({'goal_id':f'goal_{idx+1}','label':g['label'],'term_months':term,'target_krw':target,'initial_allocated_krw':seed,'principal_at_deadline_krw':total,'shortfall_krw':max(0,target-total),'base_fixed_krw':level,'schedule':tranches,'feasible':total>=target})
    # The full-budget variant directs remaining monthly capacity to the latest
    # deadline as a separate reserve. The user may keep it liquid instead.
    # Preserve the minimum target projection for transparent choice.
    last=rows[-1];term=last['term_months'];last['minimum_target_principal_krw']=last['principal_at_deadline_krw']
    extra=sum(capacity[:term]);last['extra_if_full_budget_krw']=extra
    if extra:
        payments=[0]*term
        for chunk in last['schedule']:
            for m in range(chunk['from_month']-1,chunk['to_month']):payments[m]=chunk['monthly_total_krw']
        for m in range(term):payments[m]+=capacity[m];capacity[m]=0
        start=0;tranches=[];level=last['base_fixed_krw']
        for m in range(1,term+1):
            if m==term or payments[m]!=payments[start]:
                tranches.append({'from_month':start+1,'to_month':m,'monthly_total_krw':payments[start],'base_fixed_krw':level,'separate_topup_krw':payments[start]-level});start=m
        last['schedule']=tranches;last['principal_at_deadline_krw']+=extra
        last['shortfall_krw']=max(0,last['target_krw']-last['principal_at_deadline_krw']);last['feasible']=last['shortfall_krw']==0
    monthly=[budget-r for r in capacity]
    assert all(0<=m<=budget for m in monthly) and sum(r['initial_allocated_krw'] for r in rows)<=initial
    return {'basis':'principal_only','goals':rows,'monthly_budget_krw':budget,'monthly_used_krw':monthly,'unused_initial_krw':available,'feasible':all(r['feasible'] for r in rows),'rule':'월 예산 전액 사용 가정. 목표 충족 후 남는 예산은 최장기 목표의 별도 추가 저축으로 배정하되 선택 사항. 목표 만기금은 다른 목표에 자동 합산하지 않음. 추가 납입은 별도 저축으로 분리.'}

