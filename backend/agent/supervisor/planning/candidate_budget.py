"""계획의 독립 검색 목적별 후보 예산. facts는 별도 한도만 사용한다."""
from copy import deepcopy
from agent.supervisor.engine.contracts import SupervisorContractError, validate_plan
from agent.contracts.search_spec import normalize_spec, SearchSpecError, delegated, executed_for

SEARCH_AGENTS = frozenset({'product','policy'})
DEFAULT_CANDIDATE_LIMIT = 3
MAX_CANDIDATES_PER_AGENT = 6
FACT_LIMIT = {'max_targets':10,'max_records':30}


def candidate_limits(plan,scenario):
    validate_plan(plan,scenario)
    limits={}
    for agent in sorted(SEARCH_AGENTS):
        work=[]
        for t in sorted(plan['tasks'],key=lambda t:t['task_id']):
            if t['agent']!=agent: continue
            try: spec=normalize_spec(agent,t.get('search_spec'),t['depends_on'])
            except SearchSpecError as exc: raise SupervisorContractError(str(exc)) from None
            if spec['mode']=='facts': limits[t['task_id']]=0
            else: work.append((t['task_id'],spec.get('requested_limit',3)))
        if len(work)>MAX_CANDIDATES_PER_AGENT: raise SupervisorContractError('검색 목적이 너무 많습니다. 독립 추천 작업을 통합/간소화하세요.')
        for tid,_ in work: limits[tid]=1
        remaining=MAX_CANDIDATES_PER_AGENT-len(work)
        while remaining:
            changed=False
            for tid,cap in work:
                if remaining and limits[tid]<cap:
                    limits[tid]+=1; remaining-=1; changed=True
            if not changed: break
    return limits


def apply_candidate_limits(plan,scenario,previous=None):
    plan=deepcopy(plan); limits=candidate_limits(plan,scenario)
    for t in plan['tasks']:
        t.pop('candidate_limit',None); t.pop('fact_limit',None)
        if t['task_id'] in limits:
            t['candidate_limit']=limits[t['task_id']]
            if t['search_spec']['mode'] in {'facts','mixed'}: t['fact_limit']=deepcopy(FACT_LIMIT)
    if previous and previous.get('revision')==plan['revision']:
        old={t['task_id']:(t.get('candidate_limit'),t.get('fact_limit')) for t in previous['tasks']}
        if any(old.get(t['task_id'])!=(t.get('candidate_limit'),t.get('fact_limit')) for t in plan['tasks']):
            plan['revision']+=1
            for t in plan['tasks']: t.update(status='pending',run_id=None)
    return plan


def validate_candidate_limits(plan,scenario):
    expected=candidate_limits(plan,scenario)
    for t in plan['tasks']:
        tid=t['task_id']
        if tid not in expected:
            if 'candidate_limit' in t or 'fact_limit' in t: raise SupervisorContractError('Fund 검색 예산 금지')
            continue
        if type(t.get('candidate_limit')) is not int or t['candidate_limit']!=expected[tid]: raise SupervisorContractError('서버 후보 상한 오류')
        if t['search_spec']['mode'] in {'facts','mixed'}:
            if t.get('fact_limit')!=FACT_LIMIT: raise SupervisorContractError('서버 사실 조회 상한 오류')
        elif 'fact_limit' in t: raise SupervisorContractError('추천 전용 작업의 사실 조회 상한 금지')


def _limit(t):
    try: spec=normalize_spec(t['agent'],t.get('search_spec'),t.get('depends_on',[]))
    except (SearchSpecError,KeyError,TypeError) as exc: raise SupervisorContractError('검색 작업 계약 오류') from exc
    lim=t.get('candidate_limit')
    if type(lim) is not int or (lim!=0 if spec['mode']=='facts' else not 1<=lim<=spec.get('requested_limit',3)):
        raise SupervisorContractError('후보 상한 오류')
    if spec['mode']!='recommendations' and t.get('fact_limit')!=FACT_LIMIT: raise SupervisorContractError('사실 조회 상한 오류')
    return lim,spec


def search_agent_input(task,agent_input):
    limit,spec=_limit(task)
    if any(agent_input.get(k)!=task.get(k) for k in ('task_id','scenario_id','run_id')): raise SupervisorContractError('검색 작업 참조 불일치')
    out={**deepcopy(agent_input),'search_spec':deepcopy(spec),'candidate_limit':limit}
    if 'fact_limit' in task: out['fact_limit']=deepcopy(task['fact_limit'])
    return out


def validate_candidate_output(task,result):
    limit,spec=_limit(task)
    if any(result.get(k)!=task.get(k) for k in ('task_id','scenario_id','run_id')): raise SupervisorContractError('검색 결과 참조 불일치')
    data=result.get('data')
    if result.get('status')!='completed' and not isinstance(data,dict): return
    if result.get('status')!='completed' and not data.get('candidates') and not data.get('facts'): return
    if not isinstance(data,dict) or data.get('mode')!=spec['mode']: raise SupervisorContractError('검색 모드 불일치')
    c,f=data.get('candidates'),data.get('facts')
    if not isinstance(c,list) or not isinstance(f,list) or any(not isinstance(x,dict) for x in c+f): raise SupervisorContractError('검색 반환 배열 오류')
    if len(c)>limit or len(f)>(0 if spec['mode']=='recommendations' else FACT_LIMIT['max_records']): raise SupervisorContractError('검색 반환 상한 초과')
    ids=[x.get('candidate_id') for x in c]
    fid=[x.get('fact_id') for x in f]
    if any(not isinstance(x,str) or not x for x in ids+fid) or len(ids)!=len(set(ids)) or len(fid)!=len(set(fid)): raise SupervisorContractError('검색 반환 식별자 오류')
    meta=data.get('search_meta')
    if not isinstance(meta,dict) or meta.get('candidate_limit')!=limit or meta.get('selected_count')!=len(c) or meta.get('outcome') not in {'found','partial','no_match','unsupported_scope'}: raise SupervisorContractError('검색 상태 계약 오류')

    if data['search_meta']['outcome'] in {'no_match','unsupported_scope'} and (c or f): raise SupervisorContractError('빈 결과 상태와 반환 데이터 충돌')
    if delegated(spec) and (c or f) and meta.get('executed_spec') is not None:
        # The agent planned this search; its executed plan must keep every passed condition.
        try:
            plans = meta.get('executed_specs', [meta['executed_spec']])
            if not isinstance(plans, list) or not 1 <= len(plans) <= 2 or plans[0] != meta['executed_spec']:
                raise SearchSpecError('SEARCH_PLAN_INVALID')
            checked = [executed_for(task['agent'], spec, plan, task.get('depends_on', [])) for plan in plans]
            spec = {**checked[0], **{key: list(dict.fromkeys(v for plan in checked for v in plan.get(key, [])))
                                    for key in ('product_types', 'fact_fields')}}
        except (SearchSpecError,KeyError,TypeError) as exc: raise SupervisorContractError('검색 실행 계획이 전달 조건을 보존하지 않음') from exc
    if any(x.get('field') not in spec.get('fact_fields',[]) for x in f): raise SupervisorContractError('요청하지 않은 사실 필드')
    if task['agent']=='product' and (spec.get('product_types') or not delegated(spec)) and any(x.get('product_type') not in spec.get('product_types',[]) for x in c): raise SupervisorContractError('요청하지 않은 금융상품 유형')
    if task['agent']=='policy' and any(not x.get('policy_id') for x in c): raise SupervisorContractError('정책 ID 누락')
    if any(x.get('eligibility',{}).get('status') not in {'eligible','needs_check'} for x in c): raise SupervisorContractError('부적격 추천 금지')
