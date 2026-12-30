"""Supervisor와 검색 Agent가 함께 쓰는 검색 명령 계약. 외부 의존성 없음."""
from __future__ import annotations
from copy import deepcopy
from datetime import date
import json
import math
from agent.contracts.retrieval import normalize_retrieval, discovery_requested, lexical_requested, retrieval_schema

MODES = {'recommendations','facts','mixed'}
DOMAINS = {'product','policy'}
PRODUCT_TYPES = {'deposit','savings','loan'}
NUMERIC = {'term_months','base_rate','max_rate','min_rate','average_rate','min_subscription_amount_krw','monthly_limit_krw','principal_limit_krw'}
OPTION_FIELDS = {'term_months','base_rate','max_rate','min_rate','average_rate','rate_type','saving_type','repayment_type'}
PRODUCT_FIELDS = NUMERIC | {'rate_type','saving_type','repayment_type','join_method','institution_id','institution_group','loan_subtype','disclosure_status'}
# 금감원 권역(financial_group)과 같은 값. 그래프에 권역이 없어 기관명으로 판별한다.
INSTITUTION_GROUPS = {'bank','savings_bank','insurance'}


def institution_group(name):
    """기관명으로 권역을 판별한다. 현재 카탈로그의 저축은행은 모두 '저축은행', 보험사는 '보험'을 이름에 포함한다."""
    if not isinstance(name,str) or not name.strip(): return None
    if '저축은행' in name: return 'savings_bank'
    if '보험' in name: return 'insurance'
    return 'bank'
POLICY_FIELDS = {'application_status','application_start_date','application_end_date'}
PRODUCT_SORT = NUMERIC
POLICY_SORT = {'semantic_score'}
TARGETS = {'product': {'product_id','product_name','holding_id','liability_id'}, 'policy': {'policy_id','policy_name','enrollment_id'}}
FACT_FIELDS = {
    'product': {'annual_rate_pct','principal_krw','original_principal_krw','balance_krw','monthly_contribution_krw','monthly_payment_krw','early_termination_terms','early_repayment_terms','repayment_method','maturity_date','opened_at','rate_type','rate_options','eligible_member','join_method','special_condition','additional_note','product_name','institution_name','min_subscription_amount_krw','contract_snapshot_ref'},
    'policy': {'benefits','application_period','application_status','application_method','application_url','eligibility_conditions','duplication_rules','clawback_rules','amount_krw','payment_frequency','start_date','end_date','status','policy_name','contract_snapshot_ref','policy_description','income_condition_note','min_age','max_age','application_start_date','application_end_date'},
}
REF_FIELDS = {'holding_id': {'annual_rate_pct','principal_krw','balance_krw','monthly_contribution_krw'}, 'liability_id': {'annual_rate_pct','balance_krw','original_principal_krw','monthly_payment_krw'}, 'enrollment_id': {'amount_krw'}}
RECORDS = {'holding_id':'holdings','liability_id':'liabilities','enrollment_id':'policy_benefits'}
BENEFIT_TYPES = {'cash_support','matching_contribution','interest_subsidy','tax_benefit','loan_support','expense_support'}
BENEFIT_ALIASES = {'loan':'loan_support','interest_support':'interest_subsidy','matching_support':'matching_contribution','지원금':'cash_support','매칭지원금':'matching_contribution'}
REVIEW_KINDS = {'require_benefit_type','exclude_benefit_type','join_condition','contract_condition'}
KEYS = {'mode','product_types','semantic_query','targets','fact_fields','filters','sort','review_focus','review_constraints','requested_limit','retrieval'}
# A delegated request: the Supervisor states the task purpose (mode), the user's
# explicit conditions and verified IDs; the specialist agent plans the search
# itself (target interpretation, search terms, retrieval strategy, extra fields).
PLANNING = 'planning'
AGENT_PLANNED = 'agent'
AGENT_OWNED = {'semantic_query','retrieval'}
DELEGATED_KEYS = (KEYS - AGENT_OWNED) | {PLANNING}

# Search results expose candidates as '<domain>:<catalog id>' (candidate_id). A
# follow-up facts task may cite that form; the catalog lookup needs the bare ID.
CANDIDATE_PREFIX = {'product_id':'product:','policy_id':'policy:'}


class SearchSpecError(ValueError):
    pass


def catalog_id(kind, value):
    prefix=CANDIDATE_PREFIX.get(kind)
    if prefix and value.startswith(prefix):
        value=value[len(prefix):].strip()
        if not value: raise SearchSpecError('SEARCH_SPEC_INVALID_TARGET_ID')
    return value

class UnresolvedReference(SearchSpecError):
    pass


def text(v, n=500):
    return isinstance(v,str) and bool(v.strip()) and len(v)<=n


def number(v):
    return type(v) in (int,float) and math.isfinite(v)


def benefit_type(value):
    return BENEFIT_ALIASES.get(value,value) if isinstance(value,str) else None


def _obj(x, allowed, required=()):
    if not isinstance(x,dict) or set(x)-set(allowed) or not set(required)<=set(x):
        raise SearchSpecError('SEARCH_SPEC_INVALID_KEYS')


def _list(x, max_len, *, required=False):
    if not isinstance(x,list) or len(x)>max_len or (required and not x):
        raise SearchSpecError('SEARCH_SPEC_INVALID_LIST')
    return x


def _unique(xs):
    s=[json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False) for x in xs]
    if len(s)!=len(set(s)):
        raise SearchSpecError('SEARCH_SPEC_DUPLICATE')


# DB 적재 코드의 분류명에 대한 의미가 같은 표기만 정규화한다.
# 원리금균등/원금균등을 분할상환으로 합치는 등 제약 완화는 금지한다.
_VALUE_ALIASES = {
    'rate_type': {'고정':'고정금리','변동':'변동금리','fixed':'고정금리','variable':'변동금리','simple':'단리','compound':'복리','F':'고정금리','C':'변동금리','S':'단리','M':'복리'},
    'saving_type': {'정액':'정액적립식','자유':'자유적립식','정액적립':'정액적립식','자유적립':'자유적립식','S':'정액적립식','F':'자유적립식'},
    'repayment_type': {'만기일시상환':'만기일시상환방식','분할상환':'분할상환방식','S':'만기일시상환방식','D':'분할상환방식'},
}


def _canonical_value(field,v):
    if not isinstance(v,str): return v
    if field.endswith('_date'):
        try: return date.fromisoformat(v).isoformat()
        except ValueError: return v
    return _VALUE_ALIASES.get(field,{}).get(v,v)


def _scalar(field,v):
    if field in NUMERIC:
        if not number(v): raise SearchSpecError('SEARCH_SPEC_INVALID_NUMBER')
        if field=='term_months' and (type(v) is not int or not 1<=v<=600): raise SearchSpecError('SEARCH_SPEC_INVALID_TERM')
        if field.endswith('_krw') and (type(v) is not int or v<0): raise SearchSpecError('SEARCH_SPEC_INVALID_AMOUNT')
    elif field.endswith('_date'):
        if not isinstance(v,str): raise SearchSpecError('SEARCH_SPEC_INVALID_DATE')
        try: date.fromisoformat(v)
        except ValueError: raise SearchSpecError('SEARCH_SPEC_INVALID_DATE') from None
    elif not text(v,120): raise SearchSpecError('SEARCH_SPEC_INVALID_VALUE')
    elif field in {'application_status','disclosure_status'} and v not in {'active','expired','upcoming','unknown'}:
        raise SearchSpecError('SEARCH_SPEC_INVALID_STATUS')
    elif field=='institution_group' and v not in INSTITUTION_GROUPS:
        raise SearchSpecError('SEARCH_SPEC_INVALID_INSTITUTION_GROUP')


def delegated(spec):
    return isinstance(spec,dict) and spec.get(PLANNING)==AGENT_PLANNED


def normalize_spec(agent, raw, depends_on=()):
    """형식/도메인/명시 조건을 검증한다. 사용자 값을 임의 생성하지 않는다.

    A delegated request (planning='agent') is validated for the conditions it
    carries only; the agent's own plan supplies the rest (see merge_delegated).
    """
    if agent not in DOMAINS:
        if raw is not None: raise SearchSpecError('SEARCH_SPEC_FORBIDDEN')
        return None
    lenient=isinstance(raw,dict) and PLANNING in raw
    if lenient:
        _obj(raw,DELEGATED_KEYS,{PLANNING})
        if raw[PLANNING]!=AGENT_PLANNED: raise SearchSpecError('SEARCH_SPEC_INVALID_PLANNING')
    else:
        _obj(raw,KEYS,{'mode'})
    spec=deepcopy(raw)
    mode=spec.get('mode')
    if mode not in MODES and not (lenient and mode is None): raise SearchSpecError('SEARCH_SPEC_INVALID_MODE')
    rec=mode!='facts'; facts=mode!='recommendations'
    retrieval=normalize_retrieval(agent,spec,SearchSpecError)
    if retrieval is not None: spec['retrieval']=retrieval
    if 'semantic_query' in spec and agent=='policy' and not text(spec['semantic_query'],600): raise SearchSpecError('SEARCH_SPEC_POLICY_QUERY_REQUIRED')
    discovery=discovery_requested(agent,spec)
    kinds=_list(spec.get('product_types',[]),3)
    if any(k not in PRODUCT_TYPES for k in kinds) or len(set(kinds))!=len(kinds): raise SearchSpecError('SEARCH_SPEC_INVALID_PRODUCT_TYPE')
    if agent=='product':
        if rec and not kinds and not lenient: raise SearchSpecError('SEARCH_SPEC_PRODUCT_TYPE_REQUIRED')
        if 'loan' in kinds and len(kinds)>1: raise SearchSpecError('SEARCH_SPEC_SPLIT_LOAN_AND_SAVINGS')
        if 'semantic_query' in spec: raise SearchSpecError('SEARCH_SPEC_WRONG_DOMAIN')
    else:
        if kinds or (rec and not lenient and not text(spec.get('semantic_query'),600) and not lexical_requested(spec)): raise SearchSpecError('SEARCH_SPEC_POLICY_QUERY_REQUIRED')
        if not rec and 'semantic_query' in spec and not discovery: raise SearchSpecError('SEARCH_SPEC_FACTS_ONLY')
    if mode=='facts' and any(k in spec for k in ('filters','sort','requested_limit','product_types')):
        raise SearchSpecError('SEARCH_SPEC_FACTS_ONLY')
    if 'requested_limit' in spec and (type(spec['requested_limit']) is not int or not 1<=spec['requested_limit']<=3):
        raise SearchSpecError('SEARCH_SPEC_INVALID_REQUESTED_LIMIT')
    targets=_list(spec.get('targets',[]),10,required=facts and not discovery and not lenient)
    fields=_list(spec.get('fact_fields',[]),30,required=facts and not lenient)
    if mode=='recommendations' and (targets or fields): raise SearchSpecError('SEARCH_SPEC_RECOMMENDATIONS_ONLY')
    for target in targets:
        _obj(target,{'kind','id','name','institution_name'},{'kind'})
        kind=target['kind']
        if kind not in TARGETS[agent]: raise SearchSpecError('SEARCH_SPEC_INVALID_TARGET')
        if kind.endswith('_name'):
            if not text(target.get('name'),200) or 'id' in target or ('institution_name' in target and (kind!='product_name' or not text(target['institution_name'],200))): raise SearchSpecError('SEARCH_SPEC_INVALID_TARGET_NAME')
        elif not text(target.get('id'),200) or set(target)!={'kind','id'}: raise SearchSpecError('SEARCH_SPEC_INVALID_TARGET_ID')
        else: target['id']=catalog_id(kind,target['id'])
    if any(f not in FACT_FIELDS[agent] for f in fields): raise SearchSpecError('SEARCH_SPEC_INVALID_FACT_FIELD')
    _unique(targets); _unique(fields)
    filters=_list(spec.get('filters',[]),12); allowed=PRODUCT_FIELDS if agent=='product' else POLICY_FIELDS
    for f in filters:
        _obj(f,{'field','op','value','value_ref'},{'field','op'})
        field,op=f['field'],f['op']
        if field not in allowed or op not in {'eq','gt','gte','lt','lte','in'} or ('value' in f)==('value_ref' in f): raise SearchSpecError('SEARCH_SPEC_INVALID_FILTER')
        if field not in NUMERIC and not field.endswith('_date') and op not in {'eq','in'}: raise SearchSpecError('SEARCH_SPEC_INVALID_OPERATOR')
        if 'value' in f:
            vals=_list(f['value'],12,required=True) if op=='in' else [f['value']]
            for v in vals: _scalar(field,v)
            vals=[_canonical_value(field,v) for v in vals]
            f['value']=vals if op=='in' else vals[0]
        else:
            if op=='in' or field not in NUMERIC: raise SearchSpecError('SEARCH_SPEC_INVALID_REFERENCE_OPERATOR')
            ref=f['value_ref']; _obj(ref,{'kind','id','field','task_id','entity_id'},{'kind','field'})
            if ref['kind']=='upstream':
                if set(ref)!={'kind','task_id','entity_id','field'} or ref['task_id'] not in depends_on or not text(ref['entity_id'],200) or ref['field'] not in set.union(*REF_FIELDS.values()): raise SearchSpecError('SEARCH_SPEC_INVALID_UPSTREAM_REF')
            elif ref['kind'] not in REF_FIELDS or set(ref)!={'kind','id','field'} or not text(ref['id'],200) or ref['field'] not in REF_FIELDS[ref['kind']]: raise SearchSpecError('SEARCH_SPEC_INVALID_REFERENCE')
            # 금리와 금액/기간의 혼합을 금지한다.
            if (field.endswith('_rate') and ref['field']!='annual_rate_pct') or (field.endswith('_krw') and not ref['field'].endswith('_krw')) or field=='term_months': raise SearchSpecError('SEARCH_SPEC_REFERENCE_UNIT_MISMATCH')
        if agent=='product' and kinds:
            if field in {'base_rate','saving_type','term_months','min_subscription_amount_krw'} and 'loan' in kinds: raise SearchSpecError('SEARCH_SPEC_INCOMPATIBLE_PRODUCT_FIELD')
            if field in {'min_rate','average_rate','repayment_type','loan_subtype'} and set(kinds)!={'loan'}: raise SearchSpecError('SEARCH_SPEC_INCOMPATIBLE_PRODUCT_FIELD')
            if field=='max_rate' and 'loan' in kinds and len(kinds)>1: raise SearchSpecError('SEARCH_SPEC_INCOMPARABLE_RATE_BASIS')
    _unique(filters)
    # 같은 필드의 상충하는 정형 조건은 사전에 차단한다.
    for field in allowed:
        fs=[f for f in filters if f['field']==field and 'value' in f]
        eq=[f['value'] for f in fs if f['op']=='eq']; ins=[f['value'] for f in fs if f['op']=='in']
        bounds=[f for f in fs if f['op'] in {'gt','gte','lt','lte'}]
        if eq and any(v!=eq[0] for v in eq): raise SearchSpecError('SEARCH_SPEC_CONFLICT')
        possible=([eq[0]] if eq else ins[0] if ins else None)
        if possible is not None and not any(all(v in group for group in ins) and all(compare(v,f['op'],f['value']) for f in bounds) for v in possible): raise SearchSpecError('SEARCH_SPEC_CONFLICT')
        low=[f for f in bounds if f['op'] in {'gt','gte'}]; high=[f for f in bounds if f['op'] in {'lt','lte'}]
        if any(a['value']>b['value'] or (a['value']==b['value'] and ('gt'==a['op'] or 'lt'==b['op'])) for a in low for b in high): raise SearchSpecError('SEARCH_SPEC_CONFLICT')
    sorts=_list(spec.get('sort',[]),4); sort_allowed=PRODUCT_SORT if agent=='product' else POLICY_SORT
    for s in sorts:
        _obj(s,{'field','direction'},{'field','direction'})
        if s['field'] not in sort_allowed or s['direction'] not in {'asc','desc'}: raise SearchSpecError('SEARCH_SPEC_INVALID_SORT')
        if agent=='product' and 'loan' in kinds and (len(kinds)>1 or s['field'] in {'base_rate','term_months','min_subscription_amount_krw'}): raise SearchSpecError('SEARCH_SPEC_INCOMPARABLE_SORT')
        if agent=='product' and 'loan' not in kinds and s['field'] in {'min_rate','average_rate'}: raise SearchSpecError('SEARCH_SPEC_INCOMPARABLE_SORT')
    if len({s['field'] for s in sorts})!=len(sorts): raise SearchSpecError('SEARCH_SPEC_DUPLICATE_SORT')
    focus=_list(spec.get('review_focus',[]),8)
    if any(not text(v,250) for v in focus): raise SearchSpecError('SEARCH_SPEC_INVALID_REVIEW_FOCUS')
    reviews=_list(spec.get('review_constraints',[]),8)
    for c in reviews:
        _obj(c,{'kind','value','required'},{'kind','value','required'})
        if c['kind'] not in REVIEW_KINDS or type(c['required']) is not bool or not text(c['value'],250): raise SearchSpecError('SEARCH_SPEC_INVALID_REVIEW')
        if c['kind'].endswith('_benefit_type'):
            if agent!='policy' or benefit_type(c['value']) not in BENEFIT_TYPES: raise SearchSpecError('SEARCH_SPEC_INVALID_BENEFIT')
            c['value']=benefit_type(c['value'])
    _unique(reviews)
    return spec


def delegate_spec(agent, raw, depends_on=()):
    """A Supervisor search command as a delegated request.

    The Supervisor owns the task purpose (mode), the user's explicit conditions and
    verified IDs. Search terms and retrieval strategy (AGENT_OWNED) are dropped unread:
    the specialist agent plans them; every remaining condition is validated. Non-search agents keep the plain contract (None).
    """
    if agent not in DOMAINS or raw is None: return normalize_spec(agent, raw, depends_on)
    if not isinstance(raw, dict): raise SearchSpecError('SEARCH_SPEC_INVALID_TYPE')
    out = {k: deepcopy(v) for k, v in raw.items() if k not in AGENT_OWNED}
    out[PLANNING] = AGENT_PLANNED
    if out.get('mode') not in MODES: raise SearchSpecError('SEARCH_SPEC_INVALID_MODE')
    return normalize_spec(agent, out, depends_on)


def executable_request(agent, request, depends_on=()):
    """The delegated request as a complete spec, when it already is one."""
    try:return normalize_spec(agent,{k:v for k,v in request.items() if k!=PLANNING},depends_on)
    except SearchSpecError:return None


def _same_target(a,b):
    return a.get('kind')==b.get('kind') and (a.get('id') or normal_target(a.get('name')))==(b.get('id') or normal_target(b.get('name')))


def normal_target(name):
    return ''.join(str(name or '').split()).lower()


def merge_delegated(agent, request, planned, depends_on=()):
    """The agent's plan, with every condition of the delegated request preserved.

    The request's mode, product types, verified IDs, filters, sort and limit win;
    the plan contributes target interpretation, search terms, strategy and extra
    fact fields. A plan of another mode is not a plan for this task.
    """
    plan=normalize_spec(agent,planned,depends_on)
    if request.get('mode') and plan['mode']!=request['mode']:raise SearchSpecError('SEARCH_PLAN_MODE_MISMATCH')
    out=deepcopy(plan)
    if plan['mode']!='facts' and request.get('product_types'):
        kinds=[k for k in out.get('product_types',[]) if k in request['product_types']]
        out['product_types']=kinds or list(request['product_types'])
    asked=request.get('targets') or []
    if asked:
        # Verified IDs are kept exactly; a user-named target may be interpreted by
        # the plan (e.g. institution and product name separated), else kept as is.
        current=out.get('targets') or []
        named=[t for t in current if t['kind'].endswith('_name')]
        for t in asked:
            if any(_same_target(t,x) for x in current):continue
            if t['kind'].endswith('_name') and named:continue
            current.append(deepcopy(t))
        out['targets']=current
    if request.get('fact_fields'):
        out['fact_fields']=list(dict.fromkeys([*request['fact_fields'],*out.get('fact_fields',[])]))[:30]
    if request.get('filters'):
        fixed={f['field'] for f in request['filters']}
        out['filters']=[*(f for f in out.get('filters',[]) if f['field'] not in fixed),*deepcopy(request['filters'])][:12]
    for key in ('sort','requested_limit'):
        if key in request:out[key]=deepcopy(request[key])
    # A Supervisor budget (mode given) is kept as dispatched; a plan's own count
    # ("금리 제일 높은 것" read as 1) must not undercut it and fail the task.
    if request.get('mode') and 'requested_limit' not in request:out.pop('requested_limit',None)
    for key in ('review_focus','review_constraints'):
        if request.get(key):
            merged=[*deepcopy(request[key]),*(x for x in out.get(key,[]) if x not in request[key])]
            out[key]=merged[:8]
    if out['mode']=='facts':
        for key in ('filters','sort','requested_limit','product_types'):out.pop(key,None)
    return normalize_spec(agent,out,depends_on)


def executed_for(agent, request, executed, depends_on=()):
    """The spec a delegated task actually ran, when it preserves every request condition.

    Raises SearchSpecError when the executed plan dropped or changed a condition the
    Supervisor passed (mode, product types, verified IDs, filters, sort, limit, fields).
    """
    if not delegated(request): return request
    spec=normalize_spec(agent,executed,depends_on)
    if delegated(spec): raise SearchSpecError('SEARCH_PLAN_NOT_EXECUTABLE')
    if request.get('mode') and spec['mode']!=request['mode']: raise SearchSpecError('SEARCH_PLAN_MODE_MISMATCH')
    if request.get('product_types') and not set(spec.get('product_types',[]))<=set(request['product_types']):
        raise SearchSpecError('SEARCH_PLAN_PRODUCT_TYPE_CHANGED')
    if not set(request.get('fact_fields',[]))<=set(spec.get('fact_fields',[])): raise SearchSpecError('SEARCH_PLAN_FIELD_DROPPED')
    ids=[t for t in request.get('targets',[]) if not t['kind'].endswith('_name')]
    if any(t not in spec.get('targets',[]) for t in ids): raise SearchSpecError('SEARCH_PLAN_TARGET_CHANGED')
    if spec['mode']!='facts':
        if any(f not in spec.get('filters',[]) for f in request.get('filters',[])): raise SearchSpecError('SEARCH_PLAN_FILTER_DROPPED')
        if any(spec.get(k)!=request[k] for k in ('sort','requested_limit') if k in request): raise SearchSpecError('SEARCH_PLAN_ORDER_CHANGED')
    return spec


def compare(actual,op,value):
    if actual is None: return False
    if op=='in': return any(compare(actual,'eq',v) for v in value)
    if (type(actual) is not type(value)) and not (number(actual) and number(value)): return False
    if op=='eq': return actual==value
    return {'gt':lambda:actual>value,'gte':lambda:actual>=value,'lt':lambda:actual<value,'lte':lambda:actual<=value}[op]()


def resolve_spec(agent, raw, profile, upstream):
    spec=normalize_spec(agent,raw,upstream.keys())
    for f in spec.get('filters',[]):
        if 'value_ref' not in f: continue
        ref=f.pop('value_ref'); kind=ref['kind']
        if kind=='upstream':
            result=upstream.get(ref['task_id'],{})
            facts=result.get('data',{}).get('facts',[]) if result.get('status')=='completed' else []
            matches=[x['value'] for x in facts if x.get('entity_ref',{}).get('id')==ref['entity_id'] and x.get('field')==ref['field'] and x.get('status') in {'verified','user_reported'} and x.get('value') is not None]
        else:
            rows=profile.get('financial_profile',{}).get(RECORDS[kind]) or []
            matches=[x.get(ref['field']) for x in rows if x.get(kind)==ref['id'] and x.get('status')=='active']
        if len(matches)!=1 or matches[0] is None: raise UnresolvedReference('SEARCH_REFERENCE_UNRESOLVED')
        f['value']=matches[0]
    return normalize_spec(agent,spec,upstream.keys())


def spec_schema():
    """LLM의 기존 structured output에 노출할 JSON Schema. 서버 검증이 정본."""
    s={'type':'string'}; scalar={'anyOf':[s,{'type':'number'},{'type':'boolean'}]}
    def enum(values): return {'type':'string','enum':sorted(values)}
    def obj(p,req=()): return {'type':'object','properties':p,'required':list(req),'additionalProperties':False}
    def arr(i,n): return {'type':'array','items':i,'maxItems':n}
    ref=obj({'kind':enum(set(REF_FIELDS)|{'upstream'}),'id':s,'task_id':s,'entity_id':s,'field':enum(set.union(*REF_FIELDS.values()))},['kind','field'])
    return obj({'mode':enum(MODES),'product_types':arr(enum(PRODUCT_TYPES),3),'semantic_query':s,
        'targets':arr(obj({'kind':enum(TARGETS['product']|TARGETS['policy']),'id':s,'name':s,'institution_name':s},['kind']),10),
        'fact_fields':arr(enum(FACT_FIELDS['product']|FACT_FIELDS['policy']),30),
        'filters':arr(obj({'field':enum(PRODUCT_FIELDS|POLICY_FIELDS),'op':enum({'eq','gt','gte','lt','lte','in'}),'value':{'anyOf':[scalar,arr(scalar,12)]},'value_ref':ref},['field','op']),12),
        'sort':arr(obj({'field':enum(PRODUCT_SORT|POLICY_SORT),'direction':enum({'asc','desc'})},['field','direction']),4),
        'review_focus':arr(s,8),'review_constraints':arr(obj({'kind':enum(REVIEW_KINDS),'value':s,'required':{'type':'boolean'}},['kind','value','required']),8),
        'requested_limit':{'type':'integer','minimum':1,'maximum':3},'retrieval':retrieval_schema()},['mode'])


RANKABLE_RATES = frozenset(('base_rate', 'max_rate', 'min_rate', 'average_rate'))


def requested_rate_sort(data, agent='product'):
    """The rate a product search ranked its candidates by, only when it was requested.

    The default order (no requested sort) and combined plans with different sorts
    have no single rate basis. Returns {'field', 'direction'} or None.
    """
    if agent != 'product' or not isinstance(data, dict):
        return None
    meta = data.get('search_meta') if isinstance(data.get('search_meta'), dict) else {}
    # A single-candidate projection carries only the order it was ranked by.
    if isinstance(meta.get('rank_basis'), dict) and 'executed_spec' not in meta and 'executed_specs' not in meta:
        meta = {'executed_spec': {'sort': [meta['rank_basis']]}}
    specs = meta.get('executed_specs') if isinstance(meta.get('executed_specs'), list) and meta.get('executed_specs') else [meta.get('executed_spec')]
    sorts = [spec.get('sort') if isinstance(spec, dict) and isinstance(spec.get('sort'), list) else [] for spec in specs]
    if not sorts[0] or any(s != sorts[0] for s in sorts) or not isinstance(sorts[0][0], dict):
        return None
    first = sorts[0][0]
    if first.get('field') not in RANKABLE_RATES or first.get('direction') not in ('asc', 'desc'):
        return None
    return {'field': first['field'], 'direction': first['direction']}
