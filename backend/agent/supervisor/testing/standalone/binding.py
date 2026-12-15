"""Scoped, server-owned input projection. Never add unsupported TaskDraft keys."""
from copy import deepcopy
from agent.supervisor.engine.semantic_contracts import ContractError
from agent.supervisor.planning.semantic.composer import scope_fields


def build_binding(selection, request, ctx, task):
    scope = selection.scope
    fields = scope_fields(request)
    facts, profile = {}, {}
    for key, row in ctx['resolved'].items():
        if scope not in fields[key]['consumers']:
            continue
        s, field = key
        if s == scope:
            facts[field] = deepcopy(row)
        elif s == 'authenticated_profile':
            domain, name = field.split('.', 1)
            profile.setdefault(domain, {})[name] = deepcopy(row)
    memory = []
    for row in ctx['memory'].get(scope, {}).get('items', []):
        # Historical items are never numerical calculation inputs.
        if row['usage'] in {'historical_comparison','reference_only'} and task['agent'] != 'fund':
            memory.append(deepcopy(row))
    return {'task_id': task['task_id'], 'scope': scope, 'user_query': selection.quote,
            'constraints': deepcopy(list(selection.constraints)), 'facts': facts,
            'profile': profile, 'memory': memory}


def project_binding(bindings, task_id):
    """Explicit lookup only; no fallback to a global context."""
    if task_id not in bindings or bindings[task_id]['task_id'] != task_id:
        raise ContractError('MISSING_TASK_BINDING')
    return deepcopy(bindings[task_id])
