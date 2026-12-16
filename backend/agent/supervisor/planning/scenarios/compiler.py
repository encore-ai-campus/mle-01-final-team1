"""Compile a branch specification before the node compiler assigns any work."""
from agent.supervisor.planning.scenarios.registry import scenario_recipe

def compile_scenarios(template_id, facts, contract_text=''):
    recipe=scenario_recipe(template_id)
    def val(key):return (facts.get(key) or {}).get('value')
    horizon=val('term_months') if template_id=='fixed_rate_comparison' else val('horizon_months')
    scenarios=[]
    for branch in recipe.branches:
        label=branch.label
        notes=branch.notes
        if template_id in {'contract_switch','deposit_switch','policy_switch'}:notes=contract_text+' '+notes
        if template_id=='fixed_rate_comparison':
            r=val('rate_a_pct' if branch.id=='rate_a' else 'rate_b_pct')
            if r is not None:label=f'연 {r:g}%';notes+=f'; 비교 금리 연 {r:g}%'
        assumptions={'notes':notes}
        if branch.allocation_pct:assumptions['allocation_pct']=dict(branch.allocation_pct)
        if type(horizon) is int:assumptions['horizon_months']=horizon
        scenarios.append({'id':branch.id,'label':label,'overrides':{},'assumptions':assumptions})
    return scenarios,list(recipe.checks),recipe.mode
