"""Pure arithmetic for scenario-local consultation calculations."""
from decimal import Decimal, ROUND_HALF_UP, ROUND_UP


def savings_principal(monthly, months):
    return monthly * months


def deposit_allocation(total, reserve):
    if reserve > total: raise ValueError('RESERVE_EXCEEDS_ASSETS')
    return total - reserve


def housing_gap(deposit, own_funds):
    return max(0, deposit-own_funds)


def schedule_goals(monthly_budget, goals):
    """Fixed allocations during each goal's initial term; freed money goes to a
    separate liquid savings bucket for the next unfinished goal. No interest or
    policy grants. Goal records are not actual financial contracts."""
    if not goals or len(goals)>12 or len({g['goal_ref'] for g in goals})!=len(goals):raise ValueError('INVALID_GOALS')
    goals=sorted(goals,key=lambda g:(g['term_months'],g['goal_ref']))
    remaining=monthly_budget; fixed={}; principal={}; extra={}
    for g in goals:
        ref=g['goal_ref']; need=max(0,g['target_amount_krw']-g.get('initial_goal_assets_krw',0)); term=g['term_months']
        alloc=remaining if g is goals[-1] else min(remaining,(need+term-1)//term)
        fixed[ref]=alloc;remaining-=alloc;principal[ref]=0;extra[ref]=0
    schedule=[]
    for month in range(1,max(g['term_months'] for g in goals)+1):
        active=[g for g in goals if month<=g['term_months']]; row={'month':month,'monthly_budget_krw':monthly_budget}; used=0
        for g in active:
            ref=g['goal_ref']; amt=fixed[ref];principal[ref]+=amt;used+=amt;row[ref+'_fixed_krw']=amt
        if active:
            target=active[0]['goal_ref']; leftover=monthly_budget-used; extra[target]+=leftover;row[target+'_liquid_krw']=leftover;used+=leftover
        row['monthly_allocation_krw']=used;schedule.append(row)
    roadmap=[]
    for g in goals:
        ref=g['goal_ref'];initial=g.get('initial_goal_assets_krw',0);total=initial+principal[ref]+extra[ref]
        roadmap.append({'goal_ref':ref,'term_months':g['term_months'],'target_amount_krw':g['target_amount_krw'],'monthly_allocation_krw':fixed[ref],'fixed_principal_krw':principal[ref],'additional_liquid_savings_krw':extra[ref],'projected_goal_amount_krw':total,'funding_gap_krw':max(0,g['target_amount_krw']-total)})
    return {'roadmap':roadmap,'schedule':schedule,'monthly_budget_krw':monthly_budget,'assumptions':['Fixed monthly contribution stays unchanged; freed allocation is held separately as liquid savings. No interest or grants included.']}


def termination_estimate(monthly, paid_months, assumed_rate, timing):
    # A simplified explicitly assumed rate applies uniformly to each installment.
    rate=Decimal(str(assumed_rate))/100; n=paid_months
    exposure=Decimal(n*(n+(1 if timing=='beginning' else -1)))/2
    interest=int((Decimal(monthly)*rate*exposure/12).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    principal=monthly*n
    return {'principal_krw':principal,'gross_interest_krw':interest,'estimated_refund_krw':principal+interest,'assumptions':['Conditional estimate only; actual early termination formula, taxes and fees must be verified.']}


def switch_break_even(monthly, term, elapsed, contract_rate, termination_rate):
    """Lowest common new rate at which terminating a savings contract and switching
    matches keeping it, at the original maturity (simple interest, monthly
    contributions at the start of each month, before tax).

    keep:   monthly*term principal + interest at the contract rate.
    switch: the refund (paid principal + assumed termination interest) is
            re-deposited for the remaining months, and the same monthly amount
            goes into a new savings for those months; both at the new rate r.
    Both strategies invest the same principal, so the threshold is linear in r.
    """
    remaining=term-elapsed
    if remaining<=0: raise ValueError('NO_REMAINING_MONTHS')
    m=Decimal(monthly)
    def interest(rate, months): return m*Decimal(str(rate))/100*Decimal(months*(months+1))/2/12
    keep_interest=interest(contract_rate,term); refund_interest=interest(termination_rate,elapsed)
    refund=m*elapsed+refund_interest
    # Interest earned per 1%p of new rate over the remaining months.
    per_pct=(refund*remaining/12+m*Decimal(remaining*(remaining+1))/2/12)/100
    gap=keep_interest-refund_interest
    rate=max(Decimal(0),gap/per_pct).quantize(Decimal('0.01'),rounding=ROUND_UP)
    whole=lambda x:int(x.quantize(Decimal('1'),rounding=ROUND_HALF_UP))
    return {'remaining_months':remaining,'keep_interest_krw':whole(keep_interest),'refund_krw':whole(refund),
            'break_even_rate_pct':rate}
