"""Production bridge for the authenticated prepare_context operation.

Never writes the DB; only projects verified Profile output into native State.
Unrepresentable multi-scope facts remain guidance, not shared dispatcher inputs.
"""
from copy import deepcopy
from dataclasses import replace
from agent.supervisor.engine.semantic_contracts import ContractError
from agent.supervisor.planning.semantic.composer import scope_fields, request_for_unresolved
from agent.supervisor.context.profile.profile_contract import prepare_request, decode_response
from agent.supervisor.context.profile.resolver import public_questions
from agent.supervisor.context.continuity.session import prior_rows, known_rows
from agent.supervisor.engine.execution.template_scopes import (
    KEY as TEMPLATE_INPUTS, answer_key, independent, overlapping_fields, prior_fact,
    scoped_questions, store_inputs,
)


def _defer_provisional_inputs(request, source):
    """Do not promote a current-turn ambiguous match to a validated session value."""
    from agent.profile.scoped_consultation_adapter import provisional_fields
    from agent.consultation.savings_terms import minimum_requested

    context = source.get('consultation_context') or {}
    facts = context.get('facts') or {}
    if not facts:
        return source, set()
    confirmed = {key for q in source.get('pending_input') or [] if q.get('status') == 'resolved'
                 for key in q.get('answers') or {}}
    held = {(scope, field) for scope, field in provisional_fields(request, facts=facts)
            if not (scope == 'template:saving_recommendation' and field == 'term_months'
                    and minimum_requested(facts))
            and field not in confirmed and (row := facts.get(field))
            and row.get('source') == 'user_reported' and row.get('source_turn_id') == source['turn_id']}
    if not held:
        return source, held
    names = {field for _, field in held}
    remaining = {k: v for k, v in facts.items() if k not in names}
    return {**source, 'consultation_context': {**context, 'facts': remaining}}, held


def seed_facts(request, source, validator):
    allowed=scope_fields(request)
    counts={f:sum(1 for s,k in allowed if k==f and s!='authenticated_profile') for _,f in allowed}
    facts=(source.get('consultation_context') or {}).get('facts') or {}
    seed={}
    answers=[]
    for scope,field in allowed:
        if scope=='authenticated_profile':
            domain,name=field.split('.',1)
            value=(source.get(domain) or {}).get(name)
            origin='authenticated_profile'; ref=source['turn_id']
        else:
            row=(facts.get(field) if counts[field]==1 else prior_fact(source,scope,field)) or {}
            if row.get('source') not in {'user_reported','derived'}: continue
            value=row.get('value'); origin='derived' if row['source']=='derived' else 'validated_session'
            ref=row.get('source_turn_id') or source['turn_id']
        if value is not None:
            try:
                seed[scope,field]={'scope':scope,'field':field,'value':validator.validate_value(field,value),'source':origin,'source_ref':ref}
            except (ValueError,TypeError,KeyError): pass
    # Fresh multi-goal values already parsed from the user's exact message
    # are request-local inputs, not a Profile database read or a new memory.
    if request.get('template_ids') == ['multi_goal_planning'] and source.get('phase') == 'planning':
        from agent.consultation.scope import registry_for, roadmap_values
        roadmap = roadmap_values(registry_for(source), request['user_query'], source['turn_id'])
        if roadmap:
            for scope, field in allowed:
                if scope == 'authenticated_profile' or counts[field] != 1 or field not in roadmap:
                    continue
                key = (scope, field)
                value = validator.validate_value(field, roadmap[field])
                if key in seed and seed[key]['value'] != value:
                    raise ContractError('CONFLICT_WITH_SERVER_VALIDATED_INPUT')
                seed[key] = {'scope': scope, 'field': field, 'value': value,
                             'source': 'validated_session', 'source_ref': source['turn_id']}
    template = (request.get('template_ids') or [None])[0]
    if (template in ('contract_switch', 'maintain_and_add') and len(request['template_ids']) == 1
            and source.get('phase') in ('planning', 'waiting_for_user')):
        # The registry of the original question stays its owner while waiting, so
        # an answer to another field does not turn a derived value into a question.
        from agent.consultation.scope import derived_comparison_inputs
        for field, row in derived_comparison_inputs(source, request['user_query']).items():
            key = ('template:' + template, field)
            if key in allowed and key not in seed:
                seed[key] = {'scope': key[0], 'field': field, 'value': validator.validate_value(field, row['value']),
                             'source': 'derived', 'source_ref': source['turn_id']}
    for q in source.get('pending_input') or []:
        if q.get('status')!='resolved' or q.get('scenario_id') is not None or q.get('target') not in {'profile','supervisor'}: continue
        for field,value in (q.get('answers') or {}).items():
            matches=[key for key in allowed if key[1]==field]
            key=matches[0] if len(matches)==1 else answer_key(source,q['id'],matches)
            if key is None: continue
            value=validator.validate_value(field,value)
            if key in seed and seed[key]['value']!=value and key[0]!='authenticated_profile':
                raise ContractError('CONFLICT_WITH_SERVER_VALIDATED_INPUT')
            answers.append({'question_id':q['id'],'scope':key[0],'field':field,'value':value})
            if key[0]!='authenticated_profile':
                seed[key]={'scope':key[0],'field':field,'value':value,'source':'user_confirmation','source_ref':q['id']}
    return seed,answers


def hold_changes(raw, request, held):
    """Ask for a carried input whose new value the user did not state.

    A relative amount ("10만원 더") is a real quote of the message, so the Profile
    may return it as the new total. It is neither that nor the previous value.
    """
    from agent.supervisor.context.continuity.changes import change_question
    from agent.supervisor.planning.tasks.registry import REGISTRY
    required={(r['scope'],r['field']) for r in request['required_information']}
    held=[key for key in sorted(held) if key in required]
    if not held or not isinstance(raw,dict) or raw.get('status')=='failed':
        return raw
    raw=deepcopy(raw)
    raw['resolved_information']=[r for r in raw['resolved_information'] if (r['scope'],r['field']) not in held]
    raw['missing_information']=[r for r in raw['missing_information'] if (r['scope'],r['field']) not in held]
    questions=[]
    for q in raw['pending_questions']:
        fields=[f for f in q['fields'] if (q['scope'],f) not in held]
        if fields==q['fields']:questions.append(q)
        elif fields:raise ContractError('HELD_CHANGE_QUESTION_CONFLICT')
    for scope,field in held:
        label=next((r.label for r in REGISTRY[scope.removeprefix('template:')].requirements if r.field==field),'변경할 조건')
        raw['missing_information'].append({'scope':scope,'field':field,'status':'ambiguous'})
        questions.append({'id':'change_'+field,'scope':scope,'fields':[field],'question':change_question(field,label)})
    raw['pending_questions']=questions
    raw['status']='waiting_for_user'
    return raw


def resolve_saved_savings_capacity(ctx, request, *, validator, held, provisional):
    """Bind an authenticated saved capacity to this recommendation's input.

    This is request-local projection only. It does not update Profile, and a
    current-turn value has already resolved the contribution before this runs.
    Capacity planning also treats the saved amount as sufficient cash-flow
    input, so it does not ask for the values that would otherwise be used to
    recalculate that amount.
    """
    template_ids = request.get('template_ids')
    if template_ids not in (['saving_recommendation'], ['savings_capacity_planning']) \
            or held or provisional:
        return ctx

    capacity_key = ('authenticated_profile',
                    'financial_profile.reported_monthly_savings_capacity_krw')
    contribution_key = ('template:saving_recommendation', 'monthly_contribution_krw')
    required = {(r['scope'], r['field']) for r in request['required_information']}
    if template_ids == ['saving_recommendation']:
        if contribution_key not in required or contribution_key in ctx['resolved']:
            return ctx

    capacity = ctx['resolved'].get(capacity_key)
    if not capacity or capacity.get('source') != 'authenticated_profile':
        return ctx
    value = capacity.get('value')
    if type(value) is not int or value <= 0:
        return ctx
    updated = deepcopy(ctx)
    if template_ids == ['saving_recommendation']:
        try:
            value = validator.validate_value('monthly_contribution_krw', value)
        except (ValueError, TypeError, KeyError):
            return ctx
        if any(
            contribution_key[1] in q.get('fields', [])
            and q.get('fields', []) != [contribution_key[1]]
            for q in ctx['questions']
        ):
            return ctx
        updated['resolved'][contribution_key] = {
            'scope': contribution_key[0], 'field': contribution_key[1],
            'value': value, 'source': 'derived',
            'source_ref': capacity['source_ref'],
            'derivation': 'authenticated_profile_savings_capacity',
            'derived_from': [capacity_key[1]],
        }
        updated['missing'].pop(contribution_key, None)
    else:
        skipped_fields = {
            'financial_profile.monthly_living_expenses_krw',
            'financial_profile.monthly_debt_payment_krw',
        }
        for key in list(updated['missing']):
            if key[1] in skipped_fields:
                updated['missing'].pop(key, None)
        questions = []
        for question in updated['questions']:
            remaining = [field for field in question.get('fields', [])
                         if field not in skipped_fields]
            if not remaining:
                continue
            if remaining == question.get('fields', []):
                questions.append(question)
            else:
                kept = deepcopy(question)
                kept['fields'] = remaining
                questions.append(kept)
        updated['questions'] = questions

    if template_ids == ['saving_recommendation']:
        updated['questions'] = [
            q for q in updated['questions']
            if contribution_key[1] not in q.get('fields', [])
        ]
    if not updated['questions'] and updated['status'] == 'needs_user_input':
        updated['status'] = 'ready_with_gaps' if updated['missing'] else 'ready'
    return updated


def prepare(supervisor, source, selection, fields, validator):
    from agent.supervisor.engine.state import create_working_state
    from agent.supervisor.services.profile_fields import READ_FIELDS, source_with_reads, validate_overlay, validate_profile
    from agent.supervisor.engine.contracts import SupervisorContractError, validate_questions
    from agent.supervisor.services.memory import latest_user_text
    from agent.graph.execution_policy import budget_scope, measured
    req=selection.request
    port=getattr(supervisor.ports,'prepare_context',None)
    if port is None or not req or not (req['required_information'] or req['optional_information'] or req['memory']['scopes']):
        return None
    try:
        source, provisional = _defer_provisional_inputs(req, source)
        seed,answers=seed_facts(req,source,validator)
        if not request_for_unresolved(req, seed):
            return None
        # Explicit arithmetic aliases are task inputs, not permission to read a
        # similarly named real DB profile field. The Profile v1 adapter currently
        # canonicalizes these aliases as profile paths; retain native arithmetic
        # clarification for this narrow legacy case rather than substitute data.
        from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
        profile_aliases={f.rsplit('.',1)[1] for f in READ_FIELDS}
        from agent.supervisor.planning.tasks.coverage import MODES
        if (all(t in CALCULATIONS or t in MODES for t in req['template_ids'])
                and not req['memory']['scopes']
                and any(r['scope'] != 'authenticated_profile'
                        and r['field'] in profile_aliases
                        for r in req['required_information'] + req['optional_information'])):
            supervisor._note('PROFILE_CALCULATION_ALIAS_DEFERRED')
            return None
        latest=latest_user_text(source) or req['user_query']
        previous=prior_rows(getattr(selection,'active_context',None),req,
                            (selection.route.continuity or {}).get('kind'),seed,validator)
        held=getattr(selection,'held_changes',None) or frozenset()
        previous={key:row for key,row in previous.items() if key not in held and key not in provisional}
        wire=prepare_request(req,latest_user_message=latest,validated_answers=answers,
                             known_information=[*seed.values(),*known_rows(previous)])
        with budget_scope(supervisor.budget), measured(supervisor.budget,'context.prepare'):
            raw=port(wire)
        raw=hold_changes(raw,req,held)
        ctx=decode_response(req,raw,validator,seed=seed,latest_user_message=latest,validated_answers=answers,prior_information=previous)
        ctx = resolve_saved_savings_capacity(
            ctx, req, validator=validator, held=held, provisional=provisional,
        )
        work=create_working_state(deepcopy(source)); src=work['source']
        src['memory']=supervisor._skip_memory(source)
        if ctx['memory']:
            # Keep historical references scoped and separate from the legacy
            # retrieved/ranking channel. No current profile facts are inferred.
            src['memory']['scoped_context']=deepcopy(list(ctx['memory'].values()))
            src['memory']['retrieval_turn_id']=source['turn_id']
            src['memory']['retrieval_consultation_id']=source['consultation_id']
        profile,statuses={},{}
        committed=set()
        overlay={}
        for path,val in ctx['profile_updates'].items():
            if path not in READ_FIELDS: raise ContractError('NATIVE_PROFILE_FIELD_UNSUPPORTED')
            domain,name=path.split('.',1)
            src.setdefault(domain,{})[name]=deepcopy(val)
            validate_profile(domain,src[domain]); committed.add(domain)
        for path,val in ctx['profile_overlays'].items():
            if path not in READ_FIELDS: raise ContractError('NATIVE_PROFILE_FIELD_UNSUPPORTED')
            name=path.split('.',1)[1]; overlay[name]=deepcopy(val)
        if overlay:
            validate_overlay(overlay,supplied=True)
            intent=deepcopy(src.get('intent') or {})
            intent['supplied_values']={**(intent.get('supplied_values') or {}),**overlay}
            src['intent']=intent
        allowed=set(fields)&set(READ_FIELDS)
        for (scope,field),row in ctx['resolved'].items():
            if scope!='authenticated_profile': continue
            if field not in allowed: raise ContractError('NATIVE_PROFILE_FIELD_UNSUPPORTED')
            if row['source']!='authenticated_profile': continue
            domain,name=field.split('.',1)
            profile.setdefault(domain,{})[name]=deepcopy(row['value']);statuses[field]='available'
        native_missing={'missing','invalid','ambiguous','conflict','failed','access_denied','unavailable'}
        for (scope,field),status in ctx['missing'].items():
            if scope=='authenticated_profile' and field in allowed:
                statuses[field]=status if status in native_missing else 'unavailable'
        if statuses:
            work['observations'].append({'name':'profile_agent','request':{'operation':'inspect','instruction':'통합 Profile 문맥 준비','is_temporary':True,'fields':list(statuses)},
                'result':{'status':'completed','profile':deepcopy(profile),'verified_read':True,'verified_fields':deepcopy(profile),'field_status':statuses,'missing_info':[]}})
        source_with_reads(work)
        if committed: work['prepared_profile_domains']=sorted(committed)
        # The common namespace holds one value per field. Independent templates
        # keep their own inputs; any other overlapping scopes stay guided.
        overlapping=overlapping_fields(req)
        selection.scoped_inputs=independent(selection)
        context=deepcopy(src.get('consultation_context') or {}); facts=context.setdefault('facts',{})
        projected=False
        saved_capacity_key=('template:saving_recommendation','monthly_contribution_krw')
        saved_capacity_row=ctx['resolved'].get(saved_capacity_key)
        if (req.get('template_ids') == ['saving_recommendation']
                and isinstance(saved_capacity_row, dict)
                and saved_capacity_row.get('source') == 'derived'
                and saved_capacity_row.get('derivation') == 'authenticated_profile_savings_capacity'):
            old=facts.get(saved_capacity_key[1])
            if old and old.get('value') != saved_capacity_row['value']:
                raise ContractError('NATIVE_FACT_CONFLICT')
            if old is None:
                facts[saved_capacity_key[1]]={
                    'value': deepcopy(saved_capacity_row['value']),
                    'source': 'derived',
                    'source_ref': saved_capacity_row['source_ref'],
                    'derivation': saved_capacity_row['derivation'],
                    'derived_from': deepcopy(saved_capacity_row['derived_from']),
                }
                projected=True
        for (scope,field),row in ctx['resolved'].items():
            if scope=='authenticated_profile' or field in overlapping: continue
            if (scope,field) in seed and seed[scope,field]['source']!='user_confirmation': continue
            if (scope,field) in seed and field in facts and facts[field].get('value')==row['value']: continue
            if (scope,field) in ctx['reused_session_facts']:
                # Preserve the original user quote and source turn verbatim.
                # Neither the model nor the Supervisor can relabel it as a new report.
                old=ctx['reused_session_facts'][scope,field]
                if field in facts and facts[field].get('value')!=old['value']:
                    raise ContractError('NATIVE_FACT_CONFLICT')
                facts[field]=deepcopy(old); projected=True
                continue
            if row['source'] not in {'current_message','user_confirmation'}: continue
            old=facts.get(field)
            if old and old.get('value')!=row['value']: raise ContractError('NATIVE_FACT_CONFLICT')
            quote=ctx['source_quotes'].get((scope,field),'')
            if not quote and row['source']=='current_message': raise ContractError('CURRENT_FACT_PROVENANCE_REQUIRED')
            facts[field]={'value':deepcopy(row['value']),'source':'user_reported','quote':quote or '구조화 답변','source_turn_id':source['turn_id']}
            projected=True
        if req['template_ids'] == ['saving_recommendation'] and not source.get('scenario_state'):
            from agent.consultation.scope import bind_recommendation_inputs
            if bind_recommendation_inputs(context, ctx, req['user_query'], source['turn_id']):
                projected = True
        if req['template_ids'] in (['maintain_and_add'], ['contract_switch']):
            from agent.consultation.scope import bind_contract_inputs
            bind_contract_inputs(context, req['template_ids'][0], req['user_query'], source['turn_id'])
        questions,owners=ctx['questions'],{}
        if selection.scoped_inputs:
            questions,owners=scoped_questions(selection,questions)
            store_inputs(context,selection,ctx,source,owners); projected=True
        elif context.pop(TEMPLATE_INPUTS,None) is not None: projected=True
        if projected:
            src['consultation_context']=context; work['prepared_context_verified']=True
        selection.resolved_guidance={'status':ctx['status'],
             'resolved_information':list(ctx['resolved'].values()),
             'missing_information':[{'scope':s,'field':f,'status':v} for (s,f),v in ctx['missing'].items()],
             'memory_context':list(ctx['memory'].values()),
             'profile_update_count':len(ctx['profile_updates']),
             'profile_save_count':len(ctx.get('profile_save_receipts', []))}
        selection.prepared_context=ctx
        selection.scope_collision=bool(overlapping) and not selection.scoped_inputs
        if questions and not selection.scope_collision:
            # Drop agent-side IDs; merge_pending_questions creates native IDs.
            # Explicit unresolved historical references are translated to the
            # server-owned intended_subject question by native_runtime.enter.
            from agent.supervisor.engine.execution.historical_runtime import required_specs
            questions = [q for q in questions if not (
                required_specs(selection) and 'context_reference' in q['fields'])]
            if questions:
                selection.resolved_guidance['pending_questions']=validate_questions(public_questions(questions))
        from agent.supervisor.engine.execution.prepared_resume import update_resume_context
        if update_resume_context(context, selection, source):
            src['consultation_context']=context
            work['prepared_context_verified']=True
        # New service owns the reads. It may have performed an authorized write;
        # do not automatically retry through an older, potentially divergent port.
        supervisor.ports=replace(supervisor.ports, retrieve_memory=None,load_memory_context=None,load_advice_snapshot=None)
        supervisor._emit('context_resolved',{'status':ctx['status'],'profile_fields':len(statuses),'question_count':len(ctx['questions']),'profile_update_count':len(committed)},route='requirements')
        return work
    except Exception as exc:
        supervisor._note('PREPARE_CONTEXT_REJECTED',error_type=type(exc).__name__)
        raise SupervisorContractError('PROFILE_PREPARE_CONTEXT_FAILED') from None
