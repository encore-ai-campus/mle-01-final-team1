"""Deterministic scoped template composition; no LLM or DB reads."""
from copy import deepcopy
from uuid import uuid4
from agent.supervisor.engine.semantic_contracts import ContractError, MEMORY_POLICIES

PROFILE_PREFIXES = ('basic_profile.', 'financial_profile.')

def is_profile_field(field):
    return field.startswith(PROFILE_PREFIXES)


def compose(turn, route, catalog, *, reference_only=False, requirement_resolver=None):
    required={}
    optional={}
    conditional={}
    memory=[]
    for s in route.selections:
        t=catalog[s.template_id]
        for r in (requirement_resolver(s, t) if requirement_resolver else t.requirements):
            scope='authenticated_profile' if is_profile_field(r.field) else s.scope
            key=(scope,r.field)
            row={'field':r.field,'scope':scope,'stage':r.stage,'kind':r.kind,'source':r.source,
                 'label':r.label,'consumers':[s.scope]}
            if r.source not in {'user','profile','consultation'} or r.stage=='evidence':
                # Public catalogue values are not asked of the user.
                dest=conditional
            else:
                dest=required if r.required else optional
            if key in dest:
                old=dest[key]
                if (old['kind'],old['source'],old['stage'])!=(row['kind'],row['source'],row['stage']):
                    raise ContractError('INCOMPATIBLE_REQUIREMENT')
                old['consumers']=list(dict.fromkeys(old['consumers']+[s.scope]))
            else:
                dest[key]=row
        for field in t.reads:
            if not is_profile_field(field):
                raise ContractError('INVALID_PROFILE_READ_SCOPE')
            key=('authenticated_profile',field)
            row=optional.setdefault(key,{'field':field,'scope':key[0],'stage':'context','kind':'profile','source':'profile','label':field,'consumers':[]})
            if s.scope not in row['consumers']:
                row['consumers'].append(s.scope)
        policy=(s.memory_policy or 'required') if s.reference else 'required' if route.reference and len(route.selections)==1 else t.memory_policy
        if s.reference and policy=='none': raise ContractError('REFERENCE_MEMORY_POLICY_CONFLICT')
        if s.memory_policy in {'if_relevant','required'} and not s.reference: raise ContractError('UNGROUNDED_MEMORY_POLICY')
        if policy not in MEMORY_POLICIES:
            raise ContractError('MEMORY_POLICY')
        reference=s.reference or (route.reference if len(route.selections)==1 else '')
        if policy!='none':
            memory.append({'scope':s.scope,'policy':policy,'purpose':list(t.memory_purpose or ('이전 상담 또는 추천 대상 확인; 현재 조건과 분리',)),
                           'reference':reference,'allow_long_term':not bool(route.memory_opt_out)})
    if route.reference and len(route.selections)>1 and not any(s.reference for s in route.selections):
        # Do not accidentally attach a historical target to unrelated work.
        raise ContractError('UNSCOPED_HISTORICAL_REFERENCE')
    if reference_only:
        memory=[{'scope':'reference_resolution','policy':'required','purpose':['이전 상담 대상 및 의도 식별'],
                 'reference':route.reference,'allow_long_term':not bool(route.memory_opt_out)}]
    for key in set(required)&set(optional):
        required[key]['consumers']=list(dict.fromkeys(required[key]['consumers']+optional.pop(key)['consumers']))
    return {'contract_version':'context.resolve.v1','operation':'resolve_context','request_id':'ctx_'+uuid4().hex,
            'consultation_id':turn.consultation_id,'turn_id':turn.turn_id,'scenario_id':turn.scenario_id,
            'template_ids':[s.template_id for s in route.selections],
            'objectives':[{'scope':s.scope,'objective':s.purpose,'quote':s.quote,'constraints':list(s.constraints)} for s in route.selections],
            'user_query':turn.question,'required_information':list(required.values()),
            'optional_information':list(optional.values()),'conditional_information':list(conditional.values()),
            'memory':{'policy':max((m['policy'] for m in memory),key=MEMORY_POLICIES.index,default='none'),
                      'scopes':memory,'allow_long_term':not bool(route.memory_opt_out)},
            'allow_user_question':True,'allow_persistent_update':False}


def scope_fields(request):
    return {(r['scope'],r['field']):r for k in ('required_information','optional_information') for r in request[k]}


def request_needed(request):
    return bool(request['required_information'] or request['optional_information'] or request['memory']['scopes'])


def request_for_unresolved(request, seed):
    """A complete explicit pure calculation should not call Profile/Memory at all.
    Do not omit already satisfied fields from the contract when other work still needs Profile;
    seed facts stay on the server and are checked when merging the response.
    """
    if request['optional_information'] or request['memory']['scopes']:
        return True
    return any((r['scope'],r['field']) not in seed for r in request['required_information'])
