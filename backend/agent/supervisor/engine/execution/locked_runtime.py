"""Compile a confirmed Decision selection using native template contracts.

Only the Decision model chooses the purpose. No generic planner is called on
this route, including validation failure. Old approval/history/retry paths are
kept outside this boundary; no external State/Dispatcher schema is replaced.
"""
from __future__ import annotations

from copy import deepcopy
import re

from agent.supervisor.context.requirements import conflicts, derive
from agent.supervisor.engine.contracts import SupervisorContractError, validate_decision, validate_questions
from agent.supervisor.planning.adaptive import adapt_draft, available, namespace_tasks
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
from agent.supervisor.planning.tasks.commands import validate
from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.planning.tasks.info_catalog import INFO, verify_info
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS, parse_lookup
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.scenarios.registry import draft_only
from agent.supervisor.context.continuity.session import CONTEXTUAL_TEMPLATES
from agent.supervisor.engine.execution.recipe_runtime import blueprint_facts
from agent.supervisor.engine.execution.prepared_runtime import seed_facts

# Native scoped gates contain additional authorization/amount binding which
# cannot be reconstructed merely from the presence of a profile field.
SCOPED_NATIVE = frozenset({'contract_switch', 'maintain_and_add', 'multi_goal_planning'})
CONTROL = frozenset({'profile_update', 'context_correction', 'custom'})


def fail(code):
    raise SupervisorContractError(code)


def _intent(question, source, *, mode='candidate_compare', explain=False):
    from agent.supervisor.engine.nodes.template_gate import _reported_profile
    if explain:
        return {'purpose': question, 'operation': 'explain'}
    return {'purpose': question,
            'operation': 'compare' if mode == 'strategy_compare' else
                         'continue' if source.get('phase') == 'waiting_for_user' else 'new',
            'analysis_mode': mode,
            'supplied_values': _reported_profile(source.get('consultation_context') or {})}


def _fields(request):
    return request['required_information'] + request['optional_information']


def validated_rows(selection, source, validator):
    """Prefer Profile's validated scoped return; never take raw preview facts."""
    seeds, _ = seed_facts(selection.request, source, validator)
    ctx = selection.prepared_context
    if ctx is None:
        return seeds
    # Prepared context owns any ambiguous/declined/failed field. Do not make
    # a stale seed look available when the validated response says otherwise.
    rows = {k: v for k, v in seeds.items() if k not in ctx['missing']}
    rows.update(ctx['resolved'])
    return rows


def facts_for(choice, request, rows, selection):
    result = {}
    for field in _fields(request):
        if choice.scope not in field['consumers']:
            continue
        key = (field['scope'], field['field'])
        if key in rows and rows[key].get('value') is not None:
            # Keep existing proof in calculation previews; never fabricate a quote.
            result[field['field']] = deepcopy(rows[key])
    tid = choice.template_id
    if tid in CONTEXTUAL_TEMPLATES:
        result.update(blueprint_facts(choice, selection))
    # Only purely arithmetic, existing validated inputs may create new facts.
    # A quoted contract's paid principal cannot be assumed from elapsed months.
    if tid in {'deposit_allocation', 'product_policy_combination', 'loan_eligibility'}:
        derive(result, tid, choice.quote)
    return result


def _missing(choice, request, facts):
    return [r for r in request['required_information'] if choice.scope in r['consumers']
            and not available(facts, r['field'])]


def _ask_missing(question, source, missing, selection):
    # Never generate a second user question after the unified Profile already
    # returned a refusal, unavailable field, or explicit question. Only legacy
    # no-port fixtures may use native, supported clarification fields.
    if selection.prepared_context is not None:
        fail('LOCKED_REQUIRED_CONTEXT_UNAVAILABLE')
    from agent.consultation.context import field_info
    questions, seen = [], set()
    for row in missing:
        field = row['field']
        if field in seen:
            continue
        seen.add(field)
        if row['scope'] == 'authenticated_profile':
            target = 'profile'
        else:
            target = 'supervisor'
            if field_info(field)[1] == 'unsupported':
                fail('LOCKED_CLARIFICATION_FIELD_UNSUPPORTED')
        questions.append({'question': row['label'] + '을(를) 알려주세요.', 'fields': [field], 'target': target})
    decision = {'kind': 'ask_user', 'reason': '확정 템플릿의 필수 정보 확인',
                'intent': _intent(question, source), 'pending_input': validate_questions(questions)}
    validate_decision(decision)
    return decision


def _public_facts(choice, public_scope=None):
    tid = choice.template_id
    if tid in INFO:
        verified = verify_info(public_scope if public_scope is not None else choice.quote,
                               {'template_id': tid, **(choice.info or {})})
    elif tid in LOOKUPS:
        verified = parse_lookup(choice.quote, template_id=tid)
    else:
        return None
    if verified is None or verified[0] != tid:
        fail('LOCKED_PUBLIC_TARGET_NOT_VERIFIED')
    return verified[1]


def _scope_safety(selection):
    if selection.scoped_inputs:
        # Each published task is bound to its own template's verified inputs.
        return
    fields = [(r['scope'], r['field']) for r in _fields(selection.request) if r['scope'] != 'authenticated_profile']
    if selection.scope_collision or any(len({scope for scope, key in fields if key == f}) > 1 for _, f in fields):
        fail('LOCKED_DISTINCT_SCOPE_BINDING_UNSUPPORTED')
    # The existing Dispatcher shares one native monetary namespace. Even if
    # fields have different names, two separate financial calculations cannot
    # be guaranteed independent by appending prose to the objective.
    ids = [s.template_id for s in selection.route.selections if not s.scenario_branch]
    neutral = set(INFO) | set(LOOKUPS) | {'general', 'public_rate', 'policy_eligibility', 'policy_portfolio', 'product_eligibility'}
    if len([tid for tid in ids if tid not in neutral]) > 1:
        fail('LOCKED_MULTIPLE_MONETARY_SCOPES_UNSUPPORTED')


def compile_selection(selection, source, question, validator):
    """Return native Decision and diagnostics; no LLM or remote call."""
    from agent.supervisor.engine.nodes.template_gate import direct_decision, _validated_plan
    choices = tuple(selection.route.selections)
    ids = [s.template_id for s in choices]
    excluded = {e['agent'] for e in selection.route.excluded_agents}
    if not choices or any(t in CONTROL for t in ids):
        fail('LOCKED_CONTROL_ROUTE_UNSUPPORTED')
    if ids == ['general']:
        d = {'kind': 'compose', 'reason': '확정 일반 설명 템플릿', 'intent': _intent(question, source, explain=True)}
        validate_decision(d)
        return d, {'paths': [{'template_id': 'general', 'path': 'compose'}], 'waves': []}
    if any(draft_only(t) for t in ids):
        # No parent amount/positive-gap contract in the attached repository.
        fail('LOCKED_SCENARIO_AMOUNT_BINDING_NOT_VERIFIED')
    _scope_safety(selection)
    ctx = selection.prepared_context
    if ctx is not None:
        if ctx['questions']:
            fail('LOCKED_REQUIRED_QUESTIONS_PENDING')
        if any(m['policy'] == 'required' and ctx['memory'].get(m['scope'], {}).get('reference_status') != 'resolved'
               for m in selection.request['memory']['scopes']):
            fail('LOCKED_HISTORICAL_REFERENCE_UNRESOLVED')
    elif any(m['policy'] == 'required' for m in selection.request['memory']['scopes']):
        fail('LOCKED_REFERENCE_REQUIRES_VERIFIED_CONTEXT')
    # Preserve the original proven pure-calculation and scoped gates. A
    # structural preview is not enough to authorize real account comparisons.
    main = next((c for c in choices if not c.scenario_branch), choices[0])
    from agent.supervisor.planning.scoped_execution import SUPPORTED
    if main.template_id in SUPPORTED:
        from agent.supervisor.engine.execution.scoped_runtime import compile_selection_scoped
        return compile_selection_scoped(selection, source, question, validator)
    if main.template_id in SCOPED_NATIVE and (len(choices) == 1 or selection.scenario_template == main.template_id):
        why = []
        d = direct_decision(main.template_id, question, source, why=why)
        if d is not None:
            if any(t['agent'] in excluded for t in d.get('execution_plan', {}).get('tasks', [])):
                fail('LOCKED_SCOPED_WORK_EXCLUDED')
            return d, {'paths': [{'template_id': main.template_id, 'path': 'native_scoped'}], 'waves': []}
        # Keep contract authorization failures closed, but let a user restate
        # ambiguous terms through the existing server-owned clarification path.
        from agent.supervisor.engine.nodes.scoped_template_gate import clarification_for
        message = clarification_for(main.template_id, why, source)
        if message and source.get('phase')=='planning' and not source.get('pending_input'):
            pending = validate_questions([{'question':message, 'fields':['intended_subject'], 'target':'supervisor'}])
            selection.resolved_guidance = {**(selection.resolved_guidance or {}), 'pending_questions':pending}
            decision = {'kind':'ask_user','reason':'계약 조건 확인','intent':_intent(question,source),'pending_input':pending}
            return decision, {'paths':[{'template_id':main.template_id,'path':'target_held'}], 'waves':[]}
        from agent.consultation.goal_handoff import product_requested
        if (main.template_id != 'multi_goal_planning' or not product_requested(main.quote)
                or not why or why[-1] not in {'NOT_PLAN_ONLY_REQUEST', 'ROADMAP_NOT_READY', 'WAITING_FOR_USER'}):
            fail('LOCKED_SCOPED_NATIVE_BINDING_UNAVAILABLE')
    if len(choices) == 1 and main.template_id in CALCULATIONS:
        d = direct_decision(main.template_id, question, source)
        if d is not None:
            if ctx is not None and d['kind'] == 'ask_user':
                fail('LOCKED_CALCULATION_CONTEXT_UNAVAILABLE')
            if 'fund' in excluded:
                fail('LOCKED_REQUIRED_CALCULATION_EXCLUDED')
            return d, {'paths': [{'template_id': main.template_id, 'path': 'native_calculation'}], 'waves': []}
        fail('LOCKED_CALCULATION_PROVENANCE_UNAVAILABLE')
    from agent.supervisor.engine.execution.historical_runtime import (
        historical_targets, history_tasks, new_discovery, DIRECT as HISTORY_DIRECT,
    )
    historical = historical_targets(selection)
    if historical is not None and not historical:
        fail('LOCKED_HISTORICAL_TARGET_REQUIRED')
    rows = validated_rows(selection, source, validator)
    all_tasks, paths, missing, scenario = [], [], [], None
    mode = 'candidate_compare'
    goal_record = None
    policy_scopes = {}
    multi_goal = next((c for c in choices if c.template_id == 'multi_goal_planning'), None)
    if multi_goal and len(choices) > 1:
        # Only independent policy recommendations are currently proven to share
        # no goal monetary namespace. Do not invent a cross-domain dependency.
        if (selection.route.reference or any(c.reference or c.scenario_branch for c in choices)
                or any(c.template_id not in {'multi_goal_planning', 'policy_eligibility', 'policy_portfolio', 'general'} for c in choices)):
            fail('LOCKED_MULTI_GOAL_COMPOSITE_SCOPE_UNVERIFIED')
        for c in choices:
            if c.template_id in {'policy_eligibility', 'policy_portfolio'}:
                if not c.quote or c.quote not in question or c.quote in multi_goal.quote or multi_goal.quote in c.quote:
                    fail('LOCKED_MULTI_GOAL_POLICY_SCOPE_UNVERIFIED')
    for choice in choices:
        if choice.scenario_branch or choice.template_id == 'general':
            continue  # validated server-owned scenario options are attached later
        tid = choice.template_id
        history = (historical or {}).get(choice.scope)
        if history and (tid in HISTORY_DIRECT or (tid in {'policy_eligibility', 'policy_portfolio', 'loan_eligibility'} and not new_discovery(choice))):
            tasks = history_tasks(choice, history, include_named=tid == 'info_compare', used_ids=[t['task_id'] for t in all_tasks])
            if not tasks or any(t['agent'] in excluded for t in tasks):
                fail('LOCKED_HISTORICAL_AGENT_EXCLUDED')
            all_tasks.extend(tasks)
            paths.append({'template_id':tid,'path':'historical_lookup','task_ids':[t['task_id'] for t in tasks]})
            continue
        if tid in {'loan_eligibility', 'loan_refinance', 'product_search', 'institution_products', 'public_rate'}:
            kinds = (choice.info or {}).get('product_types') or []
            loan_scope = tid in {'loan_eligibility', 'loan_refinance'} or 'loan' in kinds or (tid == 'public_rate' and '대출' in choice.quote)
            if loan_scope and ('전세' not in choice.quote or re.search(r'신용대출|주택담보|주담대|자동차대출|사업자대출', choice.quote)):
                fail('LOCKED_LOAN_CATALOG_SCOPE_UNSUPPORTED')
        facts = facts_for(choice, selection.request, rows, selection)
        if tid == 'saving_recommendation' and len(choices) == 1 and 'term_months' in facts:
            from agent.consultation.savings_terms import minimum_requested
            confirmed = (source.get('consultation_context') or {}).get('facts') or {}
            if minimum_requested(confirmed) and confirmed['term_months']['value'] == facts['term_months']['value']:
                facts['term_months']['minimum'] = True
        # A single public request owns the whole current question. Do not
        # broaden a multi-purpose/branch/historical selection's quote.
        public_scope = (question if len(choices) == 1 and tid in INFO
                        and not choice.reference and not selection.route.reference
                        else choice.quote)
        public = _public_facts(choice, public_scope)
        if public is not None:
            facts = public
        if tid in CALCULATIONS:
            # Strict arithmetic scope cannot be merged into another native plan.
            fail('LOCKED_MIXED_CALCULATION_BINDING_UNSUPPORTED')
        gaps = _missing(choice, selection.request, facts)
        if gaps:
            missing.extend(gaps)
            paths.append({'template_id': tid, 'path': 'held', 'missing_fields': [r['field'] for r in gaps]})
            continue
        if conflicts(facts, tid):
            fail('LOCKED_INPUT_CONFLICT')
        if tid in {'saving_recommendation', 'product_policy_combination'}:
            deposit = tid == 'product_policy_combination' and '예금' in choice.quote and '적금' not in choice.quote
            amount_key = 'deposit_principal_krw' if deposit else 'monthly_contribution_krw'
            if not available(facts, amount_key) or facts[amount_key]['value'] <= 0:
                fail('LOCKED_NONPOSITIVE_SAVING_AMOUNT')
        if tid == 'deposit_allocation' and (not available(facts, 'deposit_principal_krw') or facts['deposit_principal_krw']['value'] <= 0):
            fail('LOCKED_NONPOSITIVE_DEPOSIT_AMOUNT')
        if tid == 'public_rate' and not any(x in choice.quote for x in ('적금', '예금')):
            fail('LOCKED_PUBLIC_PRODUCT_TYPE_UNCLEAR')
        try:
            draft = compile_template(tid, public_scope, facts)
        except (ValueError, TypeError, KeyError) as exc:
            exc.diagnostic_context = {'stage': 'compile_template', 'template_id': tid}
            raise
        # Generic strategy drafts cannot impersonate authenticated holding
        # actions. The existing parent graph validates actual upstream results.
        if draft.get('scenario_state'):
            if selection.scenario_template != tid or scenario is not None or all_tasks:
                fail('LOCKED_SCENARIO_COMPOSITION_CONFLICT')
            if (source.get('consultation_context') or {}).get('reported_contracts_v2', {}).get('records'):
                # Only the native scoped gate can reconcile a reported private contract.
                fail('LOCKED_REGISTERED_CONTRACT_BINDING_REQUIRED')
            if tid in {'deposit_switch', 'policy_switch', 'contract_maturity'}:
                fail('LOCKED_CONTRACT_SCENARIO_BINDING_REQUIRED')
            # No invented holding/loan ID, allocations, rates or hypothetical
            # action fields. A common horizon must be explicitly validated.
            if tid != 'liquidity_crisis' and not available(facts, 'horizon_months'):
                fail('LOCKED_COMPARISON_HORIZON_REQUIRED')
        try:
            if tid == 'multi_goal_planning':
                from agent.consultation.goal_handoff import product_requested
                if not product_requested(choice.quote):
                    fail('LOCKED_MULTI_GOAL_PRODUCT_INTENT_REQUIRED')
                # The recipe itself names the owned goal and its amounts.
                # Numeric sibling constraints must never be appended to every task.
                shared_constraints = tuple(c['quote'] for c in choice.constraints
                                           if not re.search(r'\d', c['quote']))
                adapted = adapt_draft(tid, draft, facts, excluded=excluded, quote='',
                                      constraints=shared_constraints)
            else:
                adapted = adapt_draft(tid, draft, facts, excluded=excluded, quote=public_scope,
                                      constraints=tuple(c['quote'] for c in choice.constraints))
        except (ValueError, TypeError, KeyError) as exc:
            exc.diagnostic_context = {'stage': 'adapt_draft', 'template_id': tid,
                                      'field': 'resolved_targets' if draft.get('execution_blocker') == 'FOLLOWUP_TARGET_REFERENCE_REQUIRED' else 'execution_contract'}
            raise
        if not adapted.tasks:
            fail('LOCKED_NO_AUTHORIZED_TASKS')
        scenario = adapted.scenario_state or scenario
        if scenario:
            mode = 'strategy_compare'
            if len([x for x in choices if not x.scenario_branch]) != 1:
                fail('LOCKED_SCENARIO_COMPOSITION_CONFLICT')
        elif REGISTRY[tid].mode == 'roadmap':
            mode = 'roadmap'
        tasks = list(adapted.tasks) if len(choices) == 1 or scenario else namespace_tasks(adapted.tasks, tid + '__')
        if tid == 'multi_goal_planning':
            from agent.consultation.goal_handoff import build_record
            if history or scenario or selection.route.reference or choice.reference:
                fail('LOCKED_MULTI_GOAL_HISTORICAL_SCOPE_UNVERIFIED')
            goal_record, owned_paths = build_record(source, selection.request['user_query'], choice.quote,
                facts, draft, tasks, '' if len(choices) == 1 else tid + '__')
            all_tasks.extend(tasks)
            paths.extend(owned_paths)
            continue
        if multi_goal and tid in {'policy_eligibility', 'policy_portfolio'}:
            policy_scopes[choice.scope] = {'quote': choice.quote, 'facts': {}}
            policy_scopes[choice.scope]['task_ids'] = [t['task_id'] for t in tasks]
        if history and new_discovery(choice):
            past_tasks = history_tasks(choice, history, used_ids=[t['task_id'] for t in all_tasks + tasks])
            if any(t['agent'] in excluded for t in past_tasks):
                fail('LOCKED_HISTORICAL_AGENT_EXCLUDED')
            for task in tasks:
                task['objective'] += ' 신규 후보는 현재 조건으로만 탐색/계산. 과거 대상·금리·자격·기존 추천 순서는 필수 조건이 아님.'
            tasks = past_tasks + tasks
        all_tasks.extend(tasks)
        paths.append({'template_id': tid, 'path': 'enhanced' if adapted.active_enhancements else 'base',
                      'enhancements': list(adapted.active_enhancements), 'omitted_tasks': list(adapted.omitted_tasks),
                      'task_ids': [t['task_id'] for t in tasks]})
    if missing:
        return _ask_missing(question, source, missing, selection), {'paths': paths, 'waves': []}
    if not all_tasks:
        fail('LOCKED_NO_AUTHORIZED_TASKS')
    waves = validate(all_tasks, (scenario or {}).get('scenarios', []))
    decision = {'kind': 'submit_plan', 'reason': '확정 템플릿의 검증된 조건부 업무 DAG',
                'intent': _intent(question, source, mode=mode), 'execution_plan': {'tasks': all_tasks}}
    if scenario:
        decision['scenario_state'] = scenario
    if goal_record:
        from agent.consultation.goal_handoff import KEY as GOAL_KEY
        from agent.consultation.template_inputs import KEY as TEMPLATE_KEY
        context = deepcopy(source.get('consultation_context') or {})
        context[GOAL_KEY] = goal_record
        if policy_scopes:
            context[TEMPLATE_KEY] = {'version': 1, 'consultation_id': source['consultation_id'],
                'scopes': {k: {'quote': v['quote'], 'facts': v['facts']} for k, v in policy_scopes.items()},
                'questions': {}, 'tasks': {tid: k for k, v in policy_scopes.items() for tid in v['task_ids']}}
        selection.scoped_context = context
    return _validated_plan(decision), {'paths': paths, 'waves': waves}
