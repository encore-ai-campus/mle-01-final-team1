"""Validate a trusted, authenticated Profile resolve response. No direct memory call.

Profile owns retrieval, answer interpretation and conflict resolution. This boundary
verifies scope/identity and prevents past memories from becoming present facts.
"""
from copy import deepcopy
from agent.supervisor.engine.semantic_contracts import ContractError, CURRENT_SOURCES, MISSING_STATES
from agent.supervisor.planning.semantic.composer import scope_fields, is_profile_field

STATUSES={'ready','ready_with_gaps','needs_user_input','confirmation_required','context_unavailable','intent_changed'}
REF_STATUSES={'resolved','unresolved','not_required'}
RETRIEVAL={'found','no_match','failed','access_denied','not_requested'}


def empty_response(request):
    return {'contract_version':request['contract_version'],'request_id':request['request_id'],
            'consultation_id':request['consultation_id'],'status':'ready','resolved_information':[],
            'missing_information':[],'memory_context':[],'pending_questions':[]}


def validate_response(request, raw, compiler, *, seed=None):
    if not isinstance(raw,dict) or set(raw)!={'contract_version','request_id','consultation_id','status','resolved_information','missing_information','memory_context','pending_questions'}:
        raise ContractError('PROFILE_RESPONSE_SCHEMA')
    for k in ('contract_version','request_id','consultation_id'):
        if raw[k]!=request[k]:
            raise ContractError('PROFILE_RESPONSE_ID_MISMATCH')
    if raw['status'] not in STATUSES:
        raise ContractError('PROFILE_STATUS')
    allowed=scope_fields(request)
    required={(r['scope'],r['field']) for r in request['required_information']}
    resolved=deepcopy(seed or {})
    missing={}
    memory={}
    questions=[]
    for key in ('resolved_information','missing_information','memory_context','pending_questions'):
        if not isinstance(raw[key],list) or len(raw[key])>max(100,len(allowed)+16):
            raise ContractError('PROFILE_RESPONSE_BOUNDS')
    seen=set()
    for row in raw['resolved_information']:
        if not isinstance(row,dict) or set(row)!={'scope','field','value','source','source_ref'}:
            raise ContractError('RESOLVED_SCHEMA')
        key=(row['scope'],row['field'])
        if key not in allowed or key in seen:
            raise ContractError('UNREQUESTED_OR_DUPLICATE_FACT')
        seen.add(key)
        if row['source'] not in CURRENT_SOURCES or not isinstance(row['source_ref'],str) or not row['source_ref'].strip():
            raise ContractError('UNVERIFIED_CURRENT_FACT')
        value=compiler.validate_value(row['field'],row['value'])
        if value is None:
            raise ContractError('NULL_IS_NOT_RESOLVED')
        row={**row,'value':value}
        if key in resolved and resolved[key]['value']!=value:
            raise ContractError('CONFLICT_WITH_SERVER_VALIDATED_INPUT')
        resolved[key]=row
    for row in raw['missing_information']:
        if not isinstance(row,dict) or set(row)!={'scope','field','status'} or row['status'] not in MISSING_STATES:
            raise ContractError('MISSING_SCHEMA')
        key=(row['scope'],row['field'])
        if key not in allowed or key in missing or key in resolved:
            raise ContractError('INVALID_MISSING_SCOPE')
        missing[key]=row['status']
    # An omitted required field is unavailable, not a fabricated user omission.
    for key in allowed:
        if key not in resolved and key not in missing:
            missing[key]='unavailable'
    memory_scopes={m['scope']:m for m in request['memory']['scopes']}
    for row in raw['memory_context']:
        base={'scope','retrieval_status','reference_status','items','reference_summary'}
        if not isinstance(row,dict) or set(row) not in (base, base|{'reference_targets'}):
            raise ContractError('MEMORY_SCHEMA')
        scope=row['scope']
        spec=memory_scopes.get(scope)
        if not spec or scope in memory:
            raise ContractError('INVALID_MEMORY_SCOPE')
        retrieval,reference=row['retrieval_status'],row['reference_status']
        if retrieval not in RETRIEVAL or reference not in REF_STATUSES:
            raise ContractError('MEMORY_STATUS')
        if not spec['allow_long_term'] and retrieval!='not_requested':
            raise ContractError('MEMORY_OPT_OUT_VIOLATION')
        if not isinstance(row['items'],list) or len(row['items'])>10 or not isinstance(row['reference_summary'],str) or len(row['reference_summary'])>1000:
            raise ContractError('MEMORY_BOUNDS')
        if retrieval=='access_denied' and (row['items'] or reference=='resolved' or row['reference_summary']):
            raise ContractError('MEMORY_ACCESS_VIOLATION')
        if reference=='resolved' and not row['reference_summary'].strip():
            raise ContractError('REFERENCE_EVIDENCE_REQUIRED')
        for item in row['items']:
            if (not isinstance(item,dict) or set(item)!={'source_ref','memory_type','content','usage','origin'}
                or not isinstance(item['source_ref'],str) or not item['source_ref']
                or item['usage'] not in {'historical_comparison','preference_only','reference_only'}
                or item['origin'] not in {'session','snapshot','memory'}
                or not isinstance(item['content'],str) or len(item['content'])>1200):raise ContractError('MEMORY_ITEM')
            if (not spec['allow_long_term'] or retrieval in {'not_requested','no_match','failed','access_denied'}) and item['origin']=='memory':
                raise ContractError('UNAUTHORIZED_MEMORY_ITEM')
        if reference=='resolved' and not row['items']:
            raise ContractError('REFERENCE_SOURCE_REQUIRED')
        if retrieval=='found' and not any(i['origin']=='memory' for i in row['items']):
            raise ContractError('FOUND_MEMORY_WITHOUT_EVIDENCE')
        from agent.supervisor.context.continuity.historical import validate_reference_targets
        validate_reference_targets(row, spec)
        memory[scope]=deepcopy(row)
    seen_q=set()
    seen_fields=set()
    reference_questions=set()
    for q in raw['pending_questions']:
        if not isinstance(q,dict) or set(q)!={'id','scope','fields','question'}:
            raise ContractError('QUESTION_SCHEMA')
        if not isinstance(q['id'],str) or not q['id'] or q['id'] in seen_q or not isinstance(q['question'],str) or not q['question'].strip() or len(q['question'])>500:
            raise ContractError('QUESTION_ID_OR_TEXT')
        if not request['allow_user_question']:
            raise ContractError('QUESTIONS_NOT_ALLOWED')
        if not isinstance(q['fields'],list) or not q['fields'] or len(set(q['fields']))!=len(q['fields']):
            raise ContractError('QUESTION_FIELDS')
        scope=q['scope']
        for f in q['fields']:
            key=(scope,f)
            if key in seen_fields:
                raise ContractError('DUPLICATE_QUESTION_FIELD')
            seen_fields.add(key)
            if f=='context_reference':
                spec=memory_scopes.get(scope)
                if not spec or spec['policy']!='required' or memory.get(scope,{}).get('reference_status')=='resolved':
                    raise ContractError('UNNECESSARY_REFERENCE_QUESTION')
                reference_questions.add(scope)
            elif key not in required or missing.get(key) not in {'missing','invalid','ambiguous','conflict'}:
                # Never convert optional, declined, DB unavailable or internal errors into a blocking question.
                raise ContractError('UNNECESSARY_OR_INTERNAL_ERROR_QUESTION')
        seen_q.add(q['id'])
        questions.append(deepcopy(q))
    if raw['status']=='needs_user_input' and not questions:
        raise ContractError('NO_ACTUAL_QUESTIONS')
    if questions and raw['status'] not in {'needs_user_input','ready_with_gaps'}:
        raise ContractError('QUESTION_STATUS_CONFLICT')
    return {'status':raw['status'],'resolved':resolved,'missing':missing,'memory':memory,'questions':questions}


def public_questions(questions):
    """Preview only. Preserve owner/target split and existing API key set.
    Caller must validate against native contract. Context-reference may require
    new compatible field mapping before enabling API integration.
    """
    out=[]
    fields_seen=set()
    for q in questions:
        # Scope-aware continuation must be integrated before projecting duplicate
        # consultation fields or the new context-reference field into legacy UI.
        if 'context_reference' in q['fields'] or fields_seen.intersection(q['fields']):
            raise ContractError('NATIVE_QUESTION_ADAPTER_REQUIRED')
        fields_seen.update(q['fields'])
        out.append({'id':q['id'],'question':q['question'],'fields':q['fields'],
                    'target':'profile' if all(is_profile_field(f) for f in q['fields']) else 'supervisor',
                    'scenario_id':None,'status':'pending'})
    return out


def json_context(ctx):
    return {'status':ctx['status'],'resolved_information':list(ctx['resolved'].values()),
            'missing_information':[{'scope':s,'field':f,'status':v} for (s,f),v in ctx['missing'].items()],
            'memory_context':list(ctx['memory'].values()),'pending_questions':ctx['questions']}
