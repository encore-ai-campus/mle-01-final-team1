"""기존 AgentBinding으로 작업 명령과 필요한 프로필만 투영한다."""
from __future__ import annotations
from copy import deepcopy
from agent.consultation.context import task_inputs
from agent.consultation.requirements import drop_unpaired_sido
from agent.contracts.search_spec import normalize_spec, RECORDS
from .engine import korea_today


def _private_refs(spec,kind):
    refs={t['id'] for t in spec.get('targets',[]) if t['kind']==kind}
    refs.update(f['value_ref']['id'] for f in spec.get('filters',[]) if f.get('value_ref',{}).get('kind')==kind)
    return refs


def _prepare(state,task):
    from agent.graph.workflow import profile_view_for_task
    agent=task['agent']; spec=normalize_spec(agent,task.get('search_spec'),task.get('depends_on',[]))
    kinds=spec.get('product_types',[])
    refs={kind:_private_refs(spec,kind) for kind in RECORDS}
    scenario=(state.get('scenario_state') or {})
    branch=next((b for b in scenario.get('scenarios',[]) if b['id']==task.get('scenario_id')), {}) if task.get('scenario_id') else {}
    if agent == 'policy' and spec['mode'] != 'facts':
        facts = task_inputs(state.get('consultation_context'), task, scenario)
        reported = {k: facts[k]['value'] for k in ('region_sido', 'region_sigungu', 'household_size')
                    if k in facts and facts[k].get('source') == 'user_reported'}
        age = facts.get('age') or {}
        if age.get('source') == 'user_reported' and age.get('self_reported') is True:
            reported['age'] = age['value']
        if reported:
            basic = dict(state.get('basic_profile') or {})
            intent = dict(state.get('intent') or {})
            supplied = dict(intent.get('supplied_values') or {})
            # Apply explicit reports only to this search view. Stale saved details
            # from a different location or age must not contaminate this request.
            if 'age' in reported:
                basic.pop('birth_date', None)
                supplied.pop('birth_date', None)
            if 'region_sido' in reported and 'region_sigungu' not in reported:
                basic.pop('region_sigungu', None)
                supplied.pop('region_sigungu', None)
            drop_unpaired_sido(basic, supplied, reported)
            intent['supplied_values'] = {**supplied, **reported}
            state = {**state, 'basic_profile': basic, 'intent': intent}
    assumptions=branch.get('assumptions',{})
    for a in assumptions.get('holding_actions',[]):
        if a.get('holding_ref'): refs['holding_id'].add(a['holding_ref'])
    for a in assumptions.get('liability_actions',[]):
        if a.get('liability_ref'): refs['liability_id'].add(a['liability_ref'])
    if agent=='policy': types=['policy']
    else:
        types=[]
        if not kinds or set(kinds)&{'deposit','savings'}: types.append('product_savings')
        if 'loan' in kinds or refs['liability_id']: types.append('product_loan')
        if not types: types=['product_savings']
    view={'basic_profile':{},'financial_profile':{}}
    for t in types:
        piece=profile_view_for_task(state,task,t,policy_as_of=korea_today() if t=='policy' else None,include_holdings=bool(refs['holding_id']),include_liabilities=bool(refs['liability_id']))
        for key,value in piece.items():
            if key in ('basic_profile','financial_profile'): view[key].update(value)
            else: view[key]=value
    if agent=='product' and set(kinds)&{'savings','loan'}:
        funds=profile_view_for_task(state,task,'fund')['financial_profile']
        for key in ('monthly_net_income_krw','monthly_living_expenses_krw','monthly_debt_payment_krw'):
            if key in funds: view['financial_profile'][key]=funds[key]
    if agent=='product' and (spec.get('review_focus') or spec['mode']!='facts'):
        basic=profile_view_for_task(state,task,'policy',policy_as_of=korea_today())['basic_profile']
        for k in ('age','birth_date','region_sido','region_sigungu','employment_status','owns_home'):
            if k in basic: view['basic_profile'][k]=basic[k]
    financial=state.get('financial_profile') or {}
    for kind,collection in RECORDS.items():
        needed=refs[kind]
        relevant=(agent=='product' and kind in {'holding_id','liability_id'}) or (agent=='policy' and kind=='enrollment_id')
        if not relevant:
            view['financial_profile'].pop(collection,None); continue
        # 수혜 이력은 중복수혜/환수 목적에만 전달. ID가 명시되면 해당 레코드만.
        all_relevant=(kind=='enrollment_id' and any(any(w in s for w in ('중복','수혜','환수','기존')) for s in spec.get('review_focus',[])))
        if not needed and not all_relevant:
            view['financial_profile'].pop(collection,None); continue
        if collection in financial:
            rows=financial[collection]
            view['financial_profile'][collection]=None if rows is None else [deepcopy(r) for r in rows if all_relevant or r.get(kind) in needed]
    if any(refs.values()) and scenario.get('baseline_ref'):
        view['baseline_ref']=scenario['baseline_ref']
    # 스냅샷 발급 서비스는 프로필 팀이 구현. 없으면 user_reported/partial로 처리.
    return {'profile_view':view}


def _prepare_policy(state,task): return _prepare(state,{**task,'agent':'policy'})
def _prepare_product(state,task): return _prepare(state,{**task,'agent':'product'})


def build_search_bindings(*,policy_searcher=None,product_searcher=None,policy_selector=None,product_selector=None,policy_planner=None,product_planner=None):
    """두 에이전트 본체의 연결 함수를 조합한다. 실제 Agent 등록은 상위 그래프가 담당한다."""
    from ..policy_agent.policy_agent_main import build_policy_binding
    from ..financial_product_agent.financial_product_agent_main import build_financial_product_binding
    return {
        'policy': build_policy_binding(policy_searcher, selector=policy_selector, planner=policy_planner),
        'product': build_financial_product_binding(product_searcher, selector=product_selector, planner=product_planner),
    }
