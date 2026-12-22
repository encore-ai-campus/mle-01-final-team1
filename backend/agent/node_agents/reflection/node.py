"""Independent, request-local Reflection stage; no authority over financial State."""
from __future__ import annotations

import os
from copy import deepcopy
from time import perf_counter

from agent.graph.execution_policy import current_budget, get_budget

from .agent import review_for_advice
from .context import obj, rows, text, compound_question, explicit_scope_signals
from .contracts import Settings


def _identity(state):
    """Bind a transient advisory to the exact current turn and task executions."""
    plan = obj(state.get('execution_plan'))
    runs = []
    reviews = obj(state.get('review_results'))
    for t in rows(plan.get('tasks')):
        if not isinstance(t, dict) or not text(t.get('task_id')):
            return None
        review = obj(reviews.get(t['task_id']))
        runs.append([t['task_id'], t.get('run_id'), t.get('status'), t.get('scenario_id'),
                     review.get('target_run_id'), obj(review.get('acceptance')).get('status')])
    if (not runs or len({r[0] for r in runs}) != len(runs)
            or not text(state.get('turn_id')) or type(plan.get('revision')) is not int):
        return None
    return {'consultation_id': state.get('consultation_id'), 'turn_id': state.get('turn_id'),
            'plan_revision': plan['revision'], 'runs': runs}


def _may_need_preparation(state, *, question_reader=None):
    """Cheap conservative preflight; native preparation is reserved for risk candidates.

    A physical task count is ONLY an admission hint for deterministic preparation.
    The actual LLM gate still uses logical template/task groups and native coverage.
    """
    tasks = rows(obj(state.get('execution_plan')).get('tasks'))
    scenarios = rows(obj(state.get('scenario_state')).get('scenarios'))
    registry = obj(obj(state.get('consultation_context')).get('scoped_registry'))
    intent = obj(state.get('intent'))
    if len(tasks) > 1 or len(scenarios) > 1 or len(rows(registry.get('goals'))) > 1:
        return True
    if intent.get('analysis_mode') == 'roadmap':
        return True
    # A single Fund task may carry multiple independent goals.
    for out in obj(state.get('agent_results')).values():
        data = obj(obj(out).get('data'))
        goals = {g.get('goal_ref') for field in ('metrics', 'goal_results')
                 for g in rows(data.get(field)) if isinstance(g, dict) and text(g.get('goal_ref'))}
        if len(goals) > 1:
            return True
        for calc in rows(data.get('calculations')):
            if not isinstance(calc, dict):
                continue
            goals.update(g['goal_ref'] for g in rows(obj(calc.get('data')).get('roadmap'))
                         if isinstance(g, dict) and text(g.get('goal_ref')))
        if len(goals) > 1:
            return True
    if question_reader is None:
        from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question
        question_reader = latest_question
    question = question_reader(state)
    original = obj(state.get('consultation_context')).get('original_query')
    effective = original if text(original) and original in question else question
    return compound_question(effective) or bool(explicit_scope_signals(state, effective))


def evaluate_stage(state, *, config=None, general=False, fast_path=False,
                   settings=None, reviewer=None, budget=None, prepare=None, preflight=None,
                   validate_context=None, allow_live_model=True):
    """Return (transient handoff, safe diagnostics); never mutate state.

    No accepted results, plan, phase, questions, advice, or comparison is replaced.
    The disabled and low-risk paths do not perform native advice preparation.
    Complex paths reuse the native read-only preparation to avoid a second
    implementation of financial validation. Nothing from it is cached in State.
    """
    started = perf_counter()
    mode = 'unknown'

    def finish(execution, reason):
        return None, {'schema_version': 'reflection.v1', 'mode': mode,
                      'execution': execution, 'reason': reason, 'trigger_codes': [],
                      'model_attempts': 0, 'finding_count': 0, 'suppressed_count': 0,
                      'hint_staged': False,
                      'elapsed_ms': round((perf_counter() - started) * 1000, 3)}

    try:
        settings = settings or Settings.for_runtime()
        mode = settings.mode
        if mode == 'off':
            return None, None
        if mode not in ('active', 'shadow'):
            return finish('unavailable', 'INVALID_MODE')
        if obj(state.get('workflow_report')).get('advice_attempts', 0):
            return finish('skipped', 'ADVICE_REPAIR')
        if general:
            return finish('not_applicable', 'GENERAL_ROUTE')
        if fast_path:
            return finish('not_applicable', 'PUBLIC_RATE_FAST_PATH')
        identity = _identity(state)
        if identity is None or not state.get('agent_results'):
            return finish('not_applicable', 'NO_USABLE_RESULTS')
        # Use existing acceptance verdicts for a cheap negative check only.
        reviews = obj(state.get('review_results'))
        if not any(t[2] == 'completed' and obj(reviews.get(t[0])).get('target_run_id') == t[1]
                   and obj(obj(reviews.get(t[0])).get('acceptance')).get('status') == 'passed'
                   for t in identity['runs']):
            return finish('not_applicable', 'NO_ACCEPTED_RESULTS')
        budget = budget if budget is not None else (get_budget(config) or current_budget())
        if budget is None:
            return finish('budget_skipped', 'NO_REQUEST_BUDGET')
        capacity = budget.planning_capacity()
        if (not budget.can_work(min_seconds=settings.timeout + 1, min_calls=1)
                or capacity['remaining_calls'] < 2
                or capacity['remaining_seconds'] < settings.timeout + 6):
            return finish('budget_skipped', 'FINAL_ADVICE_RESERVE')
        if not (preflight or _may_need_preparation)(state):
            return finish('skipped', 'NO_ADDITIONAL_REVIEW_NEEDED')
        # An injected advice model is an offline graph by default. Do not
        # unexpectedly use real credentials in existing tests/evaluations.
        if reviewer is None and not allow_live_model:
            return finish('skipped', 'OFFLINE_MODEL_INJECTED')
        if reviewer is None and (not settings.model or not os.getenv('OPENAI_API_KEY', '').strip()):
            return finish('unavailable', 'MODEL_NOT_CONFIGURED')
        if prepare is None:
            from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
            prepare = prepare_advice
        resolved, _, context = prepare(state, general=False)
        if context is None or getattr(resolved, 'info_template', None) in ('product_lookup', 'policy_lookup'):
            return finish('not_applicable', 'DETERMINISTIC_OR_UNAVAILABLE_ADVICE')
        if validate_context is None:
            from agent.node_agents.final_advice_agent.orchestration.preparation import validate_context_size
            validate_context = validate_context_size
        # The reviewer's native context check is optional-only. A limit or an
        # invalid review must not suppress the original financial answer.
        reviewed, diag = review_for_advice(state, resolved, context, config=config,
                                           budget=budget, settings=settings, reviewer=reviewer,
                                           validate_context=validate_context)
        if diag is None:
            return None, None
        diag = {**diag, 'elapsed_ms': round((perf_counter() - started) * 1000, 3)}
        hint = reviewed.get('reflection_review') if diag.get('hint_applied') else None
        # The final model context can still grow (e.g. response_instruction).
        # The diagnostic describes staging, not guaranteed actual consumption.
        diag['hint_staged'] = bool(hint)
        diag.pop('hint_applied', None)
        diag.pop('advice_context_bytes', None)
        return ({'identity': identity, 'review': deepcopy(hint)} if hint else None), diag
    except Exception:
        return finish('unavailable', 'REFLECTION_STAGE_UNAVAILABLE')


def take_advisory(state):
    """Consume only the current graph's transient handoff, not external MainState."""
    try:
        envelope = obj(state.get('reflection_advisory'))
        identity = _identity(state)
        if (not envelope or identity is None or obj(state.get('workflow_report')).get('advice_attempts', 0)
                or envelope.get('identity') != identity):
            return None
        review = envelope.get('review')
        if isinstance(review, dict) and review.get('schema_version') == 'reflection.v1' and review.get('findings'):
            return deepcopy(review)
    except Exception:
        pass
    return None
