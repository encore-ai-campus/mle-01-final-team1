"""Resume a verified Profile clarification without a new template decision.

Only the existing server-owned consultation_context is extended. Active plans,
branch-specific questions, protected approvals and unresolved scope collisions
stay on their existing native continuation paths.
"""
from copy import deepcopy
from dataclasses import asdict

from agent.supervisor.context.continuity.session import active_snapshot
from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.engine.semantic_contracts import Route, Selection, Turn
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.semantic.composer import compose
from agent.supervisor.planning.scenarios.registry import is_strategy

KEY = 'profile_preparation'


def _resumable_relation(route, active, source):
    """A new request, or a follow-up whose own snapshot stays in this context."""
    if (route.continuity or {}).get('kind', 'new') == 'new':
        return not active
    return bool(active) and active_snapshot(source) == active


def update_resume_context(context, selection, source):
    """Persist only route metadata, never raw Profile responses or DB snapshots."""
    old = context.pop(KEY, None)
    questions = (selection.resolved_guidance or {}).get('pending_questions') or []
    route = selection.route
    if (questions and not selection.scope_collision
            and not source.get('execution_plan') and not source.get('scenario_state')
            and _resumable_relation(route, selection.active_context, source)):
        context[KEY] = {
            'version': 1,
            'consultation_id': source['consultation_id'],
            'original_query': selection.request['user_query'],
            'route': asdict(route),
            'template_id': selection.template_id,
            'guided_only': selection.guided_only,
        }
    return old != context.get(KEY)


def restore_selection(supervisor, source, question, *, busy=False):
    """Restore a prior server-approved route only after all questions are answered."""
    context = source.get('consultation_context') or {}
    saved = context.get(KEY)
    if (saved is None or source.get('phase') != 'waiting_for_user' or busy
            or source.get('execution_plan') or source.get('scenario_state')
            or any(source.get(k) for k in ('basic_profile_changes', 'financial_profile_changes'))
            or (source.get('intent') or {}).get('profile_update_status') in {'waiting', 'pending'}):
        return None
    pending = source.get('pending_input') or []
    if (not pending or any(q.get('status') != 'resolved' or not q.get('answers')
                          or q.get('scenario_id') is not None
                          or q.get('target') not in {'profile', 'supervisor'} for q in pending)):
        return None
    if not callable(getattr(supervisor.ports, 'prepare_context', None)):
        raise SupervisorContractError('PROFILE_RESUME_PORT_UNAVAILABLE')
    if (supervisor.max_tool_calls <= 0 or (supervisor.budget is not None
            and not supervisor.budget.can_work(min_seconds=4, min_calls=1))):
        raise SupervisorContractError('PROFILE_RESUME_BUDGET_UNAVAILABLE')
    try:
        if (not isinstance(saved, dict) or saved.get('version') != 1
                or saved.get('consultation_id') != source.get('consultation_id')
                or saved.get('original_query') != question
                or type(saved.get('guided_only')) is not bool):
            raise ValueError('Invalid continuation identity')
        data = deepcopy(saved['route'])
        choices = tuple(Selection(**row) for row in data.pop('selections'))
        route = Route(selections=choices, **data)
        active = active_snapshot(source) if (route.continuity or {}).get('kind', 'new') != 'new' else None
        catalog = from_native()
        ids = [c.template_id for c in choices]
        if (route.kind != 'template' or not 1 <= len(ids) <= 4
                or len(ids) != len(set(ids)) or any(t not in catalog for t in ids)
                or any(not c.quote or c.quote not in question
                       or (c.reference and c.reference not in question)
                       or any(not x.get('quote') or x['quote'] not in question for x in c.constraints)
                       for c in choices)
                or any(not x.get('quote') or x['quote'] not in question for x in route.excluded_agents)
                or any(x and x not in question for x in (route.reference, route.memory_opt_out))
                or not _resumable_relation(route, active, source)):
            raise ValueError('Invalid saved route')
        strategies = [t for t in ids if is_strategy(t)]
        if len(strategies) > 1 or saved['template_id'] not in [None, *ids]:
            raise ValueError('Invalid saved template')
        from agent.supervisor.engine.execution.native_runtime import Selected, _requirements
        from agent.supervisor.engine.execution.scenario_options import resolve_options
        options = resolve_options(choices, excluded_agents=route.excluded_agents,
                                  reference=route.reference, allow=True)
        turn = Turn(source['consultation_id'], source['turn_id'], question)
        request = compose(turn, route, catalog, requirement_resolver=_requirements)
        return Selected(route, request, template_id=saved['template_id'],
                        guided_only=saved['guided_only'],
                        allowed_agents=frozenset(a for tid in ids for a in catalog[tid].agents),
                        scenario_template=strategies[0] if strategies else None,
                        scenario_options=options, active_context=active, locked=True)
    except (KeyError, TypeError, ValueError) as exc:
        raise SupervisorContractError('PROFILE_RESUME_CONTRACT_INVALID') from exc
