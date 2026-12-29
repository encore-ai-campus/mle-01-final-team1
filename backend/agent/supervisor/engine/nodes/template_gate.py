"""Template promotion gate. The old MainState and validator are the authority.

Preview-extracted amounts, contract identity guesses and arbitrary memory text
never authorize an executable plan. Only authenticated/source-validated values
and existing API clarification fields can be promoted.
"""
from agent.supervisor.planning.tasks.flows import DIRECT_TYPES
from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.engine.contracts import validate_decision, validate_questions, validate_intent_scenarios, normalize_plan
from agent.supervisor.planning.candidate_budget import apply_candidate_limits, validate_candidate_limits
from agent.supervisor.services.scenarios import prepare_scenarios
from agent.supervisor.engine.nodes.scoped_template_gate import scoped_decision, _no
from agent.supervisor.engine.nodes.calculation_gate import calculation_decision
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS,parse_lookup
from agent.supervisor.planning.tasks.info_catalog import INFO
from agent.consultation.context import field_info, checked_answer, canonical
from agent.candidates.fanout import prepare_draft
from agent.supervisor.context.requirements import required_user_fields

SIMPLE = {'saving_recommendation','deposit_allocation','product_policy_combination'}
SCOPED = frozenset({'maintain_and_add','contract_switch','multi_goal_planning'})

def _known(ctx,field):
    row=(ctx.get('facts') or {}).get(field)
    if not isinstance(row,dict) or 'value' not in row or row.get('source') not in {'user_reported','derived'}:return None
    try:return checked_answer(field,row['value'])
    except (ValueError,TypeError,KeyError):return None

def _question(field):
    label,kind=field_info(field)
    if kind=='unsupported':raise ValueError('unsupported clarification field')
    return {'question':f'{label}을(를) 알려주세요.','fields':[field],'target':'supervisor'}

def _reported_profile(ctx):
    from agent.consultation.requirements import reported_profile_values
    return reported_profile_values(ctx)

def _fresh_public_turn(source):
    """A new planning turn with no work, approval or history to preserve."""
    if source.get('phase')!='planning':return False
    if any(source.get(k) for k in ('execution_plan','scenario_state','agent_results','review_results','pending_input','basic_profile_changes','financial_profile_changes')):return False
    return not ((source.get('intent') or {}).get('profile_update_status') in {'pending','waiting'} or (source.get('consultation_context') or {}).get('historical_advice_ref'))

def _public_plan(template_id,question,facts,reason):
    draft=compile_template(template_id,question,facts)
    if not draft['execution_plan']['tasks']:return None
    return _validated_plan({'kind':'submit_plan','reason':reason,'intent':{'purpose':question,'operation':'new','analysis_mode':'candidate_compare','supplied_values':{}},'execution_plan':draft['execution_plan']})

def combined_lookup(question,source):
    from agent.supervisor.planning.tasks.lookup_catalog import split_lookups
    clauses = split_lookups(question)
    if not clauses or not _fresh_public_turn(source):
        return None
    tasks, ids = [], []
    for index,(tid,clause,facts) in enumerate(clauses):
        draft = compile_template(tid,clause,facts)
        if not draft['execution_plan']['tasks']:
            return None
        task, = draft['execution_plan']['tasks']
        tasks.append({**task, 'task_id':f'public_facts_{index+1}'})
        ids.append(tid)
    decision = _validated_plan({'kind':'submit_plan','reason':'명시된 공개 대상별 독립 조회',
        'intent':{'purpose':question,'operation':'new','analysis_mode':'candidate_compare','supplied_values':{}},
        'execution_plan':{'tasks':tasks}})
    return decision,ids


def direct_decision(template_id,question,source,*,simple_proven=False,why=None,slots=None):
    if template_id in INFO:
        # Slots are the server-grounded output of verify_info, never raw model text.
        if not slots or not _fresh_public_turn(source):return None
        return _public_plan(template_id,question,slots,'정보 요청 템플릿: 담당 에이전트와 순서만 지정')
    if template_id in LOOKUPS:
        lookup=parse_lookup(question)
        if not lookup or lookup[0]!=template_id or not _fresh_public_turn(source):return None
        return _public_plan(template_id,question,lookup[1],'명시된 공개 대상의 사실 조회만 실행')
    if template_id in CALCULATIONS:
        decision=calculation_decision(template_id,question,source)
        if decision is None:return None
        if decision['kind']=='ask_user':
            validate_decision(decision);validate_questions(decision['pending_input']);return decision
        return _validated_plan(decision)
    if template_id not in DIRECT_TYPES:return None
    ctx=source.get('consultation_context') or {}
    # Pending approval, existing tasks and previously issued scenarios must not
    # be overwritten. Replanning/revision/retry ownership remains with the old
    # validated Reason/Plan path.
    if any(source.get(k) for k in ('execution_plan','scenario_state','basic_profile_changes','financial_profile_changes','agent_results','review_results')):return _no(why,'EXISTING_WORK_STATE')
    if (source.get('intent') or {}).get('profile_update_status') in {'pending','waiting'}:return _no(why,'PROFILE_UPDATE_PENDING')
    # Retrieved memory needs review before a profile-shaped direct plan. Scoped
    # recipes are exempt: they execute only verified quotes of the current turn
    # (and the authenticated contract-intake status), which memory cannot change.
    if (source.get('memory') or {}).get('retrieval_status')=='found' and template_id not in SCOPED:return _no(why,'MEMORY_REVIEW_REQUIRED')
    if template_id in ('general','public_rate'):return None # handled by exact fast_decision
    if template_id in SIMPLE and not simple_proven:return None
    if template_id in SCOPED:
        intent={'purpose':question,'operation':'new','analysis_mode':'candidate_compare','supplied_values':_reported_profile(ctx)}
        decision=scoped_decision(template_id,question,source,intent,why)
        return _validated_plan(decision) if decision else None
    if template_id not in SIMPLE and template_id!='policy_eligibility':return None
    # Policy searches first: individual eligibility requirements come from the
    # actual returned policy, not a guessed list of universal conditions.
    deposit=template_id=='deposit_allocation' or (template_id=='product_policy_combination' and '예금' in question and '적금' not in question)
    required=required_user_fields(template_id,question)
    known={f:_known(ctx,f) for f in required}
    # Use the authenticated, explicitly saved capacity only for an unscoped
    # savings recommendation; a current consultation amount always wins.
    if not deposit and 'monthly_contribution_krw' in known and known['monthly_contribution_krw'] is None:
        saved=(source.get('financial_profile') or {}).get('reported_monthly_savings_capacity_krw')
        if saved is not None:
            try:
                known['monthly_contribution_krw']=checked_answer('monthly_contribution_krw',saved)
            except (ValueError, TypeError, KeyError):
                pass
    if deposit:
        total,reserve,principal=known.get('deposit_total_krw'),known.get('emergency_reserve_krw'),_known(ctx,'deposit_principal_krw')
        if total is not None and reserve is not None:
            if total<=reserve or (principal is not None and total-reserve!=principal):return None
            known['deposit_principal_krw']=total-reserve
    if template_id in SIMPLE and not deposit and known.get('monthly_contribution_krw') == 0:
        # A stored zero is not a usable product-search contribution. Ask for a
        # real consultation amount instead of falling back to the planner.
        known['monthly_contribution_krw'] = None
    missing=[f for f in required if known.get(f) is None]
    existing=[q for q in (source.get('pending_input') or []) if q.get('status')=='pending']
    # A prior active question is not silently erased, nor reassigned to another
    # scenario. API intake owns resolving its answers.
    if any(q.get('target')!='supervisor' or q.get('scenario_id') is not None or any(canonical(f) not in missing for f in q.get('fields',[])) for q in existing):return None
    supplied=_reported_profile(ctx)
    intent={'purpose':question,'operation':'continue' if source.get('phase')=='waiting_for_user' else 'new','analysis_mode':'candidate_compare','supplied_values':supplied}
    if missing:
        d={'kind':'ask_user','reason':'템플릿 필수 사용자 입력 확인','intent':intent,'pending_input':[_question(f) for f in missing]}
        validate_decision(d);validate_questions(d['pending_input']);return d
    # Only canonical consultation facts enter the actual recipe compiler.
    facts={k:{'value':v} for k,v in known.items() if v is not None}
    if not deposit and 'term_months' in facts:
        from agent.consultation.savings_terms import minimum_requested
        if minimum_requested(ctx['facts']):
            facts['term_months']['minimum'] = True
    draft=compile_template(template_id,question,facts)
    if draft['scenario_state'] or not draft['execution_plan']['tasks']:return None
    decision={'kind':'submit_plan','reason':'검증된 노드 명령 템플릿','intent':intent,'execution_plan':draft['execution_plan']}
    return _validated_plan(decision)


def _validated_plan(decision):
    validate_decision(decision)
    full={'profile_update_status':'not_needed',**decision['intent']}
    scenario=prepare_scenarios(decision['scenario_state'])['scenario_state'] if decision.get('scenario_state') else None
    validate_intent_scenarios(full,scenario)
    plan=apply_candidate_limits(normalize_plan(prepare_draft(decision['execution_plan'],full,scenario),None,bool(scenario)),scenario)
    validate_candidate_limits(plan,scenario)
    return decision
