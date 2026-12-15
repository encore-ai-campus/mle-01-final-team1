"""대출 유지/상환/신규차입의 가상 행동만 검증. 실제 DB 변경은 하지 않는다."""
from copy import deepcopy
from agent.supervisor.engine.contracts import SupervisorContractError

LIABILITY_ACTION_SCHEMA={'type':'array','items':{'type':'object','additionalProperties':False,'required':['action'], 'properties':{
    'action':{'type':'string','enum':['keep','repay','borrow']},'liability_ref':{'type':['string','null']},
    'amount_krw':{'type':'integer','minimum':1},'repay_all':{'type':'boolean'},
    'target_criteria':{'type':'object','additionalProperties':False,'properties':{'liability_type':{'type':'string'},'amount_krw':{'type':'integer','minimum':1},'product_ref':{'type':'string'},'term_months':{'type':'integer','minimum':1,'maximum':600},'notes':{'type':'string'}}},
    'status':{'type':['string','null'],'enum':['hypothetical','planned',None]}}}}


def normalize_liability_actions(actions,baseline):
    if not isinstance(actions,list) or len(actions)>12: raise SupervisorContractError('liability_actions must be list (max 12)')
    out=[]; seen=set()
    for a in actions:
        if not isinstance(a,dict) or set(a)-set(LIABILITY_ACTION_SCHEMA['items']['properties']) or a.get('action') not in {'keep','repay','borrow'} or a.get('status') not in {None,'hypothetical','planned'}: raise SupervisorContractError('Invalid liability action')
        action=a['action']; ref=a.get('liability_ref')
        if action=='borrow':
            if ref is not None or 'amount_krw' in a or 'repay_all' in a: raise SupervisorContractError('borrow must be hypothetical new liability')
            c=a.get('target_criteria')
            if not isinstance(c,dict) or set(c)-{'liability_type','amount_krw','product_ref','term_months','notes'} or not isinstance(c.get('liability_type'),str) or not c['liability_type'].strip(): raise SupervisorContractError('borrow target criteria required')
            if type(c.get('amount_krw')) is not int or c['amount_krw']<=0: raise SupervisorContractError('borrow amount required')
            if 'term_months' in c and (type(c['term_months']) is not int or not 1<=c['term_months']<=600): raise SupervisorContractError('invalid borrow term')
            if any(k in c and (not isinstance(c[k],str) or not c[k].strip()) for k in ('product_ref','notes')): raise SupervisorContractError('invalid borrow text')
        else:
            if not baseline or not isinstance(ref,str) or not ref.strip() or ref in seen or 'target_criteria' in a: raise SupervisorContractError('keep/repay requires unique verified baseline and liability_ref')
            seen.add(ref)
            if action=='repay':
                if ('repay_all' in a)==('amount_krw' in a) or ('repay_all' in a and a['repay_all'] is not True) or ('amount_krw' in a and (type(a['amount_krw']) is not int or a['amount_krw']<=0)): raise SupervisorContractError('repay requires amount_krw or repay_all=true')
            elif 'repay_all' in a or 'amount_krw' in a: raise SupervisorContractError('keep cannot repay')
        out.append({**deepcopy(a),'status':'hypothetical'})
    return out


def verify_liability_actions(result,confirmed,existing,state):
    """현재 조회의 active 목록 또는 검증되어 보존된 동일 baseline에서만 참조."""
    baseline=result.get('baseline_ref')
    refs={r['liability_id'] for item in confirmed for r in (item.get('profile',{}).get('financial_profile',{}).get('liabilities') or []) if r.get('status')=='active'}
    if existing.get('baseline_ref')==baseline:
        prior={a.get('liability_ref') for b in existing.get('scenarios',[]) for a in b.get('assumptions',{}).get('liability_actions',[]) if a.get('action') in {'keep','repay'}}
        current={r.get('liability_id') for r in (state.get('source',{}).get('financial_profile',{}).get('liabilities') or []) if r.get('status')=='active'}
        refs.update(prior & current)
    for b in result['scenarios']:
        for a in b.get('assumptions',{}).get('liability_actions',[]):
            if a['action'] in {'keep','repay'} and a['liability_ref'] not in refs: raise SupervisorContractError('liability_ref not present in verified baseline')
