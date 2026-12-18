"""Project existing server-issued recipe/task mappings, never infer from prose/IDs."""
from __future__ import annotations
from copy import deepcopy


def recipe_paths(instance):
    selection = getattr(instance, 'semantic_selection', None)
    diagnostics = getattr(selection, 'locked_diagnostics', None)
    if not isinstance(diagnostics, dict):
        return []
    paths = diagnostics.get('paths') or []
    return [{'template_id': row['template_id'], 'task_ids': list(row['task_ids'])}
            for row in paths if isinstance(row, dict) and isinstance(row.get('template_id'), str)
            and isinstance(row.get('task_ids'), list) and row['task_ids']
            and all(isinstance(t, str) and t for t in row['task_ids'])]


def project_bindings(state, plan, paths, known_templates):
    """Require complete nonshared coverage and unique ownership. Late candidate
    children inherit only their explicit server-issued logical template task ID.
    New independent work without explicit provenance remains unbound.
    """
    owners = {}
    for i, path in enumerate(paths):
        tid = path.get('template_id')
        if tid not in known_templates:
            return None
        for task_id in path.get('task_ids', []):
            if task_id in owners:
                return None
            owners[task_id] = (i, tid)
    branches = bool((state.get('scenario_state') or {}).get('scenarios'))
    grouped = {}
    for task in plan.get('tasks', []):
        sid = task.get('scenario_id')
        if branches and sid is None:
            continue  # shared tasks are handled by the existing dependency closure
        logical = (task.get('candidate_scope') or {}).get('template_task_id', task['task_id'])
        owner = owners.get(logical)
        if owner is None:
            return None
        grouped.setdefault((*owner, sid), []).append(task['task_id'])
    if not grouped:
        return None
    return {'consultation_id': state.get('consultation_id'), 'turn_id': state.get('turn_id'),
            'plan_revision': plan['revision'], 'bindings': [
                {'template_id': tid, 'template_instance_id': f'recipe_{i}_{n}',
                 'scenario_id': sid, 'task_ids': ids}
                for n, ((i, tid, sid), ids) in enumerate(grouped.items())]}


def refresh_bindings(state, plan, report):
    from agent.supervisor.engine.execution.scoped_runtime import has_scoped_plan, advice_bindings
    from agent.node_agents.final_advice_agent.individual_advice.registry import REGISTRY
    report.pop('advice_template_bindings', None)
    paths = report.get('recipe_template_paths') or []
    if has_scoped_plan(state, plan):
        bindings = advice_bindings(state, plan)
        if bindings is not None and any(b['template_id'] not in REGISTRY for b in bindings['bindings']):
            bindings = None
        origin = 'scoped_manifest'
    elif paths:
        bindings = project_bindings(state, plan, paths, REGISTRY)
        origin = 'locked_recipe'
    else:
        bindings, origin = None, 'not_provided'
    if bindings is not None:
        report['advice_template_bindings'] = deepcopy(bindings)
    report['advice_binding_status'] = {'status': 'explicit' if bindings is not None else 'unbound',
                                       'source': origin}
