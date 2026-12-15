"""Native template commands, validated before publication.

Standard unbranched recommendations use the existing recipe compiler, not a
second planning LLM. Protected or unrepresentable cases retain native guidance.
"""
from copy import deepcopy


SIMPLE={'saving_recommendation','deposit_allocation'}
POLICY={'policy_eligibility','policy_portfolio'}


def build_blueprints(selection, source):
    from agent.supervisor.planning.tasks.compiler import compile_template
    from agent.supervisor.context.requirements import derive, conflicts
    req=selection.request or {}
    rows=(selection.prepared_context or {}).get('resolved',{})
    native=(source.get('consultation_context') or {}).get('facts') or {}
    fields=req.get('required_information',[])+req.get('optional_information',[])
    out=[]
    for choice in selection.route.selections:
        facts={}
        for r in fields:
            if r['scope']!=choice.scope:continue
            field=r['field']; resolved=rows.get((choice.scope,field))
            # Native common facts can seed only a unique consumer.
            if resolved is None and sum(1 for x in fields if x['field']==field and x['scope']!='authenticated_profile')==1:
                resolved=native.get(field)
            if isinstance(resolved,dict) and resolved.get('value') is not None:
                facts[field]={'value':deepcopy(resolved['value'])}
        try:
            from agent.supervisor.planning.tasks.info_catalog import INFO, verify_info
            if choice.template_id in INFO:
                verified=verify_info(choice.quote, {'template_id':choice.template_id, **(choice.info or {})})
                if verified is None: continue
                facts=verified[1]
            derive(facts,choice.template_id,choice.quote)
            if conflicts(facts,choice.template_id):continue
            draft=compile_template(choice.template_id,choice.quote,facts)
            out.append({'template_id':choice.template_id,'scope':choice.scope,
                        'node_commands':draft.get('node_commands',[]),'waves':draft.get('waves',[]),
                        'checks':draft.get('checks',[]),'scenario_state':draft.get('scenario_state'),
                        'scenario_execution_policy':draft.get('scenario_execution_policy','native_validated'),
                        'execution_blocker':draft.get('execution_blocker'),
                        'branch_template_ids':draft.get('branch_template_ids',{}),
                        'conditional_tasks':draft.get('conditional_tasks',{}),
                        'advice_flow':draft.get('advice_flow')})
        except (ValueError,TypeError,KeyError):continue
    return out


def build_direct_decision(selection, source, question):
    from agent.supervisor.engine.nodes.template_gate import direct_decision, _validated_plan
    from agent.supervisor.engine.contracts import validate_decision, validate_questions
    ids=[c.template_id for c in selection.route.selections]
    if (selection.route.reference or any(c.reference for c in selection.route.selections)
            or selection.scope_collision or source.get('execution_plan') or source.get('scenario_state')
            or any(q.get('status')=='pending' for q in source.get('pending_input') or [])
            or (source.get('intent') or {}).get('profile_update_status') in {'pending','waiting'}
            or any(c['strength']=='excluded' for s in selection.route.selections for c in s.constraints)):
        return None
    # Exactly one monetary scope, optionally paired with a policy search. Two
    # different monetary scopes cannot use the existing common Dispatcher input.
    single=len(ids)==1 and ids[0] in SIMPLE|POLICY
    combined=len(ids)==2 and len(set(ids)&SIMPLE)==1 and len(set(ids)&POLICY)==1
    if not (single or combined):return None
    ctx=selection.prepared_context
    if ctx is not None:
        questions=(selection.resolved_guidance or {}).get('pending_questions',[])
        if questions:
            d={'kind':'ask_user','reason':'통합 Profile의 필수 정보 확인',
               'intent':{'purpose':question,'operation':'new','analysis_mode':'candidate_compare','supplied_values':{}},
               'pending_input':validate_questions(questions)}
            validate_decision(d);return d
        required={(r['scope'],r['field']) for r in selection.request['required_information']}
        if any(k not in ctx['resolved'] for k in required):return None
        if ctx['status']=='context_unavailable' and required:return None
    if combined:
        # Reuse the established combined recipe; its search and Fund tasks are
        # independent of the policy result. Only one monetary fact namespace.
        # The original recipe distinguishes savings/deposit from the question.
        target=next(x for x in ids if x in SIMPLE)
        if ('예금' in question and '적금' in question) or (target=='deposit_allocation' and '예금' not in question) or (target=='saving_recommendation' and '예금' in question):return None
        tid='product_policy_combination'
    else:
        tid=ids[0]
        if tid=='policy_portfolio':tid='policy_eligibility'
        # Explicit direct promotion of a fresh single task is grounded by the
        # native intake facts and the semantic selection; no extra LLM planner.
        if tid in SIMPLE:
            kind=(source.get('consultation_context') or {}).get('guided_kind')
            expected='savings' if tid=='saving_recommendation' else 'deposit'
            if kind and kind!=expected:return None
            if ctx is None and kind!=expected:return None
            if ('예금' in question and '적금' in question):return None
    d=direct_decision(tid,question,source,simple_proven=True)
    if not d:return None
    if d['kind']=='ask_user' and ctx is not None:
        # The new Profile service owns questioning; never re-ask after decline,
        # service failure, or an already resolved value.
        return None
    if d['kind']!='submit_plan':return d
    excluded={x['agent'] for x in selection.route.excluded_agents}
    tasks=d['execution_plan']['tasks']
    if any(t['agent'] in excluded for t in tasks):return None
    for task in tasks:
        choices=[s for s in selection.route.selections if (task['agent']=='policy')==(s.template_id in POLICY)]
        if len(choices)!=1:return None
        choice=choices[0]
        # Preserve verbatim constraints without dictating search implementation.
        quotes=list(dict.fromkeys([choice.quote,*[c['quote'] for c in choice.constraints]]))
        task['objective']+=' 사용자 요청 범위(원문): '+' / '.join(quotes)+'. 이 요청 범위만 수행하며 검색 및 계산 구현은 담당 Agent에 위임.'
    return _validated_plan(d)
