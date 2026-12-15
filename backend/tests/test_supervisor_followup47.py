"""Independent deterministic checks; no network, Profile DB, or API key."""
from types import SimpleNamespace as NS

import pytest

from agent.supervisor.planning.tasks.commands import Builder, value
from agent.supervisor.context.continuity import session
from agent.supervisor.engine.execution import recipe_runtime
from agent.supervisor.planning.tasks.recipes import savings, calculations

RECIPES = {
    'product_eligibility': savings.recipe_product_eligibility,
    'product_based_calculation': calculations.recipe_product_based_calculation,
    'policy_benefit_projection': calculations.recipe_policy_benefit_projection,
    'savings_capacity_planning': savings.recipe_savings_capacity_planning,
}


def choice(tid, quote, *, targets=(), types=()):
    return NS(template_id=tid, scope='template:'+tid, quote=quote,
              info={'targets': list(targets), 'product_types': list(types)})


def target(domain, name, institution=''):
    return {'domain':domain,'name':name,'institution_name':institution}


def selection(c, *, context=None, optout=''):
    return NS(route=NS(selections=(c,), memory_opt_out=optout),
              template_context={c.scope: context} if context is not None else None)


def draft(c, *, facts=None, context=None):
    sel=selection(c, context=context)
    facts={**(facts or {}), **recipe_runtime.blueprint_facts(c, sel)}
    v=lambda key: value(facts,key)
    b=Builder()
    RECIPES[c.template_id](b,c.template_id,c.quote,facts,v,v('term_months'),None,None,None,None,'','')
    return b.result(), sel


def test_named_product_eligibility():
    c=choice('product_eligibility','카카오뱅크 자유적금에 나도 가입할 수 있어?',
             targets=[target('product','자유적금','카카오뱅크')])
    d,sel=draft(c)
    tasks=d['execution_plan']['tasks']
    assert [t['agent'] for t in tasks]==['product']
    assert tasks[0]['search_spec']['targets']==[{'kind':'product_name','name':'자유적금','institution_name':'카카오뱅크'}]
    recipe_runtime.validate_recipe_plan(sel,tasks)


def test_two_products_calculated_independently():
    c=choice('product_based_calculation','A은행 정기적금과 B은행 자유적금의 만기금을 계산해줘',
             targets=[target('product','정기적금','A은행'),target('product','자유적금','B은행')])
    d,sel=draft(c,facts={'calculation_amount_krw':{'value':500000},'term_months':{'value':24}})
    assert d['waves']==[['calculation_product_1','calculation_product_2'],['product_calculation_1','product_calculation_2']]
    tasks=d['execution_plan']['tasks']
    assert tasks[1]['depends_on']==['calculation_product_1']
    assert tasks[3]['depends_on']==['calculation_product_2']
    assert all('candidate_source_task_id' not in t for t in tasks)
    recipe_runtime.validate_recipe_plan(sel,tasks)
    tasks[3]['depends_on']=[]
    with pytest.raises(ValueError,match='FOLLOWUP_EVIDENCE_DEPENDENCY_REQUIRED'):
        recipe_runtime.validate_recipe_plan(sel,tasks)


def test_wrong_product_target_rejected():
    c=choice('product_based_calculation','A은행 자유적금 만기금',targets=[target('product','자유적금','A은행')])
    d,sel=draft(c)
    tasks=d['execution_plan']['tasks']
    tasks[0]['search_spec']['targets'][0]['institution_name']='B은행'
    with pytest.raises(ValueError,match='FOLLOWUP_TARGET_MISMATCH'):
        recipe_runtime.validate_recipe_plan(sel,tasks)


def test_current_question_cannot_invent_historical_name_or_ordinal():
    c=choice('product_based_calculation','두 번째 상품에 넣으면 얼마나 받아?',
             targets=[target('product','카카오뱅크 자유적금'),target('product','두 번째 상품')])
    assert session.explicit_targets(c)==[]
    d,sel=draft(c)
    assert d['execution_plan']['tasks']==[]
    assert d['execution_blocker']=='FOLLOWUP_TARGET_REFERENCE_REQUIRED'
    with pytest.raises(ValueError,match='FOLLOWUP_TARGET_REFERENCE_REQUIRED'):
        recipe_runtime.validate_recipe_plan(sel,[{'task_id':'x','agent':'fund','depends_on':[]}])


def test_named_policy_and_product_projection_join():
    c=choice('policy_benefit_projection','청년 지원 A와 자유적금의 효과를 같이 계산해줘',
             targets=[target('policy','청년 지원 A'),target('product','자유적금')])
    d,sel=draft(c)
    tasks=d['execution_plan']['tasks']
    assert d['waves']==[['benefit_policy','benefit_product_1'],['benefit_projection']]
    assert set(tasks[-1]['depends_on'])=={'benefit_policy','benefit_product_1'}
    recipe_runtime.validate_recipe_plan(sel,tasks)
    tasks[-1]['depends_on']=['benefit_policy']
    with pytest.raises(ValueError,match='FOLLOWUP_PRODUCT_DEPENDENCY_REQUIRED'):
        recipe_runtime.validate_recipe_plan(sel,tasks)


def test_unresolved_policy_reference_is_not_replaced_by_broad_search():
    c=choice('policy_benefit_projection','아까 추천한 지원금 받으면 얼마나 모여?')
    d,sel=draft(c,context={'targets':[],'target_status':'reference_required','recommend_savings':False})
    assert d['execution_plan']['tasks']==[]
    assert d['execution_blocker']=='FOLLOWUP_TARGET_REFERENCE_REQUIRED'
    with pytest.raises(ValueError,match='FOLLOWUP_TARGET_REFERENCE_REQUIRED'):
        recipe_runtime.validate_recipe_plan(sel,[{'task_id':'policy','agent':'policy','depends_on':[]}])


def test_capacity_fund_before_product_only_if_requested():
    c=choice('savings_capacity_planning','내 월급과 생활비 기준 얼마씩 저축할까?')
    d,sel=draft(c,context={'targets':[],'target_status':'unspecified','recommend_savings':False})
    assert d['waves']==[['savings_capacity']]
    recipe_runtime.validate_recipe_plan(sel,d['execution_plan']['tasks'])
    c=choice('savings_capacity_planning','저축 여력을 계산해서 그 금액에 맞는 적금도 추천해줘',types=['savings'])
    d,sel=draft(c,context={'targets':[],'target_status':'unspecified','recommend_savings':True})
    tasks=d['execution_plan']['tasks']
    assert d['waves']==[['savings_capacity'],['capacity_product']]
    recipe_runtime.validate_recipe_plan(sel,tasks)
    tasks[-1]['depends_on']=[]
    with pytest.raises(ValueError,match='FOLLOWUP_CAPACITY_DEPENDENCY_REQUIRED'):
        recipe_runtime.validate_recipe_plan(sel,tasks)


def prior_fixture(monkeypatch, *, cards=None, denied=False):
    from agent.supervisor.context.continuity import session
    from agent.supervisor.services import advice
    monkeypatch.setattr(session,'active_snapshot',lambda source:{'advice_ref':'adv1'})
    calls=[]
    def prior(source,port):
        calls.append(port)
        return {'name':'prior_advice_snapshot','result':{'advice_ref':'adv1','status':'found',
                'historical_candidates':cards if cards is not None else [{'agent':'product','ref':'product:123'}]}}
    monkeypatch.setattr(advice,'prior_advice_observation',prior)
    src={'memory':{'last_advice_ref':'adv1','retrieval_status':'access_denied' if denied else 'not_requested'}}
    return src, {'source':src,'observations':[]}, calls


def test_single_authenticated_prior_candidate(monkeypatch):
    src,work,calls=prior_fixture(monkeypatch)
    c=choice('product_eligibility','아까 추천한 적금에 나도 가입할 수 있어?')
    sel=selection(c)
    ctx=session.resolve_template_context(sel,src,work,prior_port=object(),allow_reads=True)
    assert len(calls)==1
    assert ctx[c.scope]['targets']==[{'kind':'product_id','id':'product:123'}]
    assert ctx[c.scope]['target_status']=='verified_prior_identity'
    d,sel=draft(c,context=ctx[c.scope])
    recipe_runtime.validate_recipe_plan(sel,d['execution_plan']['tasks'])
    d['execution_plan']['tasks'][0]['search_spec']['targets'][0]['id']='456'
    with pytest.raises(ValueError,match='FOLLOWUP_TARGET_MISMATCH'):
        recipe_runtime.validate_recipe_plan(sel,d['execution_plan']['tasks'])


@pytest.mark.parametrize('quote,cards',[
    ('두 번째 상품에 가입할 수 있어?', [{'agent':'product','ref':'product:123'}]),
    ('아까 추천한 적금에 가입할 수 있어?', [{'agent':'product','ref':'product:123'},{'agent':'product','ref':'product:456'}]),
    ('아까 추천한 적금 말고 다른 상품에 가입할 수 있어?', [{'agent':'product','ref':'product:123'}]),
])
def test_ambiguous_prior_not_guessed(monkeypatch,quote,cards):
    src,work,calls=prior_fixture(monkeypatch,cards=cards)
    c=choice('product_eligibility',quote)
    ctx=session.resolve_template_context(selection(c),src,work,prior_port=object(),allow_reads=True)
    assert ctx[c.scope]['targets']==[]
    assert ctx[c.scope]['target_status']=='ambiguous_prior_identity'


@pytest.mark.parametrize('denied,optout',[(True,''),(False,'과거 기억 사용하지 마')])
def test_prior_optout_or_access_denied(monkeypatch,denied,optout):
    src,work,calls=prior_fixture(monkeypatch,denied=denied)
    c=choice('product_eligibility','아까 추천한 적금에 가입 가능해?')
    ctx=session.resolve_template_context(selection(c,optout=optout),src,work,prior_port=object(),allow_reads=True)
    assert calls==[]
    assert ctx[c.scope]['targets']==[]


def test_actual_registry_compiler_and_semantic_catalog():
    from agent.supervisor.planning.tasks.registry import REGISTRY
    from agent.supervisor.planning.tasks.compiler import RECIPES, compile_template
    from agent.supervisor.planning.tasks.flows import flow_for, DIRECT_TYPES
    from agent.supervisor.planning.semantic.catalog import from_native
    from agent.supervisor.planning.semantic.composer import compose
    from agent.supervisor.engine.semantic_contracts import Selection, Route, Turn
    from agent.contracts.search_spec import normalize_spec
    catalog=from_native()
    assert session.CONTEXTUAL_TEMPLATES <= set(REGISTRY)==set(RECIPES)==set(catalog)
    for tid in session.CONTEXTUAL_TEMPLATES:
        assert tid not in DIRECT_TYPES
        assert flow_for(tid).mode=='recipe_guided'
        c=choice(tid,'자유적금과 청년 지원 A를 검토해줘',targets=[target('product','자유적금'),target('policy','청년 지원 A')])
        facts=recipe_runtime.blueprint_facts(c,selection(c))
        draft=compile_template(tid,c.quote,facts)
        for t in draft['execution_plan']['tasks']:
            if t['agent'] in {'product','policy'}:
                normalize_spec(t['agent'],t['search_spec'],t['depends_on'])
        s=Selection(tid,c.quote,c.quote,(),'',c.info,'none')
        req=compose(Turn('consultation','turn',c.quote,()),Route('template',(s,)),catalog)
        assert req['template_ids']==[tid]
        assert req['memory']['policy']=='none'
    c=choice('savings_capacity_planning','저축 여력 계산해줘')
    s=Selection(c.template_id,c.quote,c.quote,(),'',c.info,'none')
    req=compose(Turn('consultation','turn',c.quote,()),Route('template',(s,)),catalog)
    assert {r['field'] for r in req['required_information']}=={
        'financial_profile.monthly_net_income_krw','financial_profile.monthly_living_expenses_krw','financial_profile.monthly_debt_payment_krw'}


def test_generic_policy_purpose_is_not_prior_reference():
    c=choice('policy_benefit_projection','저축 목표 달성을 위해 받을 수 있는 정책 혜택 효과를 계산해줘')
    d,sel=draft(c)
    tasks=d['execution_plan']['tasks']
    assert d['waves']==[['benefit_policy'],['benefit_projection']]
    recipe_runtime.validate_recipe_plan(sel,tasks)


def test_generic_previous_name_is_not_explicit_identity():
    c=choice('product_eligibility','아까 추천해 준 적금에 가입할 수 있어?',
             targets=[target('product','아까 추천해 준 적금')])
    assert session.explicit_targets(c)==[]


def test_unresolved_named_followup_in_mixed_plan_is_not_published():
    c=choice('product_based_calculation','두 번째 적금 만기금 계산해줘')
    other=choice('policy_search','그리고 정책도 찾아줘')
    sel=NS(route=NS(selections=(c,other)),template_context={c.scope:{'targets':[], 'target_status':'ambiguous_prior_identity'}})
    with pytest.raises(ValueError,match='FOLLOWUP_TARGET_REFERENCE_REQUIRED'):
        recipe_runtime.validate_recipe_plan(sel,[{'task_id':'policy','agent':'policy','depends_on':[]}])


def test_existing_recipe_modules_own_contextual_templates():
    from agent.supervisor.planning.tasks.compiler import RECIPES as registered
    for tid, recipe in RECIPES.items():
        assert registered[tid] is recipe
        assert recipe.__module__.rsplit('.', 1)[-1] in {'savings', 'calculations'}
