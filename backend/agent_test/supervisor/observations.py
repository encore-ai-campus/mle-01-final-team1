"""Supervisor evaluation-only observation helpers; no routing authority."""
from copy import deepcopy


def historic_failures(actual):
    """Recognize exact recorded diagnostic codes, never search arbitrary prose."""
    result = list(actual.get('semantic_failures') or [])
    if result:
        return result
    def visit(v):
        if isinstance(v, dict):
            if any(v.get(k) == 'SEMANTIC_SELECTION_FAILED' for k in ('code', 'event', 'reason_code', 'name', 'message')):
                result.append({'error_type': v.get('error_type'), 'source': 'historical_trace'})
            for item in v.values():
                if isinstance(item, (dict, list, tuple)):
                    visit(item)
        elif isinstance(v, (list, tuple)):
            for item in v:
                visit(item)
    visit(actual.get('trace', []))
    patch = actual.get('state_patch') or {}
    for key in ('diagnostics', 'decision_trace', 'supervisor_trace'):
        visit(patch.get(key, []))
    return result


def decision_status(actual):
    if not isinstance(actual, dict):
        return 'unobserved'
    attempts = actual.get('decision_attempts') or []
    decisions = actual.get('decisions') or []
    errors = historic_failures(actual)
    if decisions:
        if attempts and attempts[0].get('status') == 'error':
            return 'initial_error_then_response'
        return 'response_with_selection_error' if errors else 'response'
    if attempts or errors:
        evidence = attempts + errors
        return 'contract_error' if any(x.get('error_type') in {'ContractError', 'SupervisorContractError'} for x in evidence) else 'selection_error'
    events = (actual.get('execution_budget') or {}).get('events', [])
    if any(isinstance(e, dict) and e.get('name') == 'llm.decision' for e in events):
        return 'called_unobserved'
    return 'not_called' if 'decisions' in actual and ('decision_attempts' in actual or 'execution_budget' in actual) else 'unobserved'


def judge_view(actual, calls):
    patch = actual.get('state_patch') or {}
    composed = actual.get('composed_requests') or []
    request = composed[-1].get('request') if composed else None
    requirements = None
    if isinstance(request, dict):
        requirements = {k: deepcopy(request[k]) for k in ('required_information', 'optional_information', 'conditional_information', 'memory') if k in request}
    wire = []
    for call in actual.get('port_calls', []):
        if call.get('port') != 'prepare_context':
            continue
        req = call.get('request') or {}
        res = call.get('response') or {}
        wire.append({'request': {k: deepcopy(req[k]) for k in ('required_fields', 'optional_fields', 'conditional_fields', 'known_information', 'validated_answers', 'memory_policy', 'memory_scopes', 'allow_long_term_memory') if k in req},
                     'response': {k: deepcopy(res[k]) for k in ('status', 'resolved_information', 'missing_information', 'pending_questions', 'memory_context', 'profile_updates') if k in res}})
    # Only actual emitted work, not question copies / draft blueprints. Keep the
    # real pending question contract separate from the work requirements.
    return {'next_node': actual.get('next_node'), 'effective_template': actual.get('effective_template'),
            'published_plan': deepcopy(patch.get('execution_plan')) if actual.get('next_node') == 'plan_validator' else None,
            'scenario_state': deepcopy(patch.get('scenario_state')) if actual.get('next_node') == 'plan_validator' else None,
            'pending_input': deepcopy(patch.get('pending_input', [])), 'phase': patch.get('phase'),
            'requirements': requirements, 'resolved_information': deepcopy(composed[-1].get('resolved_information')) if composed else None,
            'missing_information': deepcopy(composed[-1].get('missing_information')) if composed else None,
            'calls': deepcopy(calls), 'prepare_context': wire, 'profile_reads': deepcopy(actual.get('profile_reads', [])),
            'memory_requests': deepcopy(actual.get('memory_requests', [])),
            'intent': {k: deepcopy(v) for k, v in (patch.get('intent') or {}).items() if k not in {'purpose', 'question', 'user_query'}},
            'profile_changes': {k: deepcopy(patch[k]) for k in ('basic_profile_changes', 'financial_profile_changes') if k in patch}}


def applied_templates(selected, effective, patch, next_node, trace):
    """Use final runtime template ID plus only observed plan option materialization.

    An ambiguous multi-template composer is not equivalent to a published plan.
    """
    if not effective:
        return None
    last = selected[-1] if selected else {}
    ids = last.get('template_ids', [])
    if effective not in ids:
        # A known direct combined recipe may publish two complementary works.
        # Require the observed binding event rather than blindly accepting proposal.
        if effective != 'product_policy_combination' or next_node != 'plan_validator':
            return [effective]
        for event in reversed(trace):
            if event.get('node') == 'template_recipe_bound':
                data = event.get('data') or event.get('detail') or event
                if isinstance(data, dict) and data.get('template_ids') == ids:
                    return list(ids)
        return None
    if len(ids) <= 1:
        return [effective]
    if last.get('scenario_template') == effective and next_node == 'plan_validator':
        tasks = (patch.get('execution_plan') or {}).get('tasks', [])
        options = last.get('scenario_options') or []
        matched = []
        for option in options:
            prefix = 'scenario_extra_' + option['branch_id'] + '_' + option['template_id'] + '_'
            if any(str(t.get('task_id', '')).startswith(prefix) and t.get('scenario_id') == option['branch_id'] for t in tasks):
                matched.append(option['template_id'])
            else:
                # A server-deduplicated public lookup may be legitimate; the
                # plan oracle verifies its actual target/fields independently.
                return None
        return [effective, *matched] if options else None
    return None
