"""Graph boundary for PASS / ADVISORY / REPAIR, with no model-owned routing."""
from __future__ import annotations

from time import perf_counter

from agent.graph.execution_policy import get_budget, current_budget
from .context import obj
from .contracts import Settings
from .node import evaluate_stage
from .repair import evaluate_repair


def run_stage(state, *, config=None, general=False, fast_path=False,
              fixed_plan_retries=False, concurrency=4, settings=None, budget=None,
              resolve=None, prepare_resolved=None, semantic_review=None,
              repair_evaluator=None, reviewer=None, allow_live_model=True):
    """Return (State delta, retry flag), without modifying input State.

    Production first runs the native reference resolver (no replay, DB or LLM).
    The optional semantic review reuses that request-local resolved inventory;
    Final Advice and Output Guard still resolve independently at their boundary.
    If repair is admitted, defer semantic review until the new runs are accepted.
    """
    from agent.graph.control import record_stage
    started = perf_counter()
    prior = obj(state.get('workflow_report'))
    mode = 'unknown'
    audit = None
    reviews = None
    repair = False
    advisory = None
    diag = None
    timings = {}
    try:
        settings = settings or Settings.for_runtime()
        mode = settings.mode
        if mode == 'off':
            return {'reflection_advisory': None}, False
        budget = budget if budget is not None else (get_budget(config) or current_budget())
        semantic = semantic_review or evaluate_stage
        # Never run a model or create a second graph repair on the composition
        # repair/fallback path. General and public-rate fast paths stay cheap.
        can_audit = (mode in ('active', 'shadow') and fixed_plan_retries and not general
                     and not fast_path and not prior.get('advice_attempts')
                     and bool(state.get('agent_results')) and bool(state.get('review_results')))
        prepare = None
        if can_audit:
            if resolve is None:
                from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state
                resolve = resolve_state
            phase_started = perf_counter()
            try:
                resolved = resolve(state, general=False)
            finally:
                timings['reference_resolution_ms'] = round((perf_counter() - phase_started) * 1000, 3)
            phase_started = perf_counter()
            try:
                reviews, repair, audit = (repair_evaluator or evaluate_repair)(
                    state, resolved, mode=mode, fixed_plan_retries=fixed_plan_retries,
                    budget=budget, concurrency=concurrency)
            finally:
                timings['integrity_audit_ms'] = round((perf_counter() - phase_started) * 1000, 3)
            if reviews is None and not repair:
                # Do not repeat deterministic native resolution inside Reflection.
                if prepare_resolved is None:
                    from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_resolved_advice
                    prepare_resolved = prepare_resolved_advice
                def prepare(_state, *, general=False):
                    return prepare_resolved(_state, resolved)
        if repair or reviews is not None:
            # No stale model hints from a rejected run; no semantic call before
            # repair. If budget denied, the original answer handles partial data.
            diag = {'schema_version': 'reflection.v1', 'mode': mode,
                    'execution': 'skipped', 'reason': 'DETERMINISTIC_INTEGRITY_REPAIR' if repair else 'CONFIRMED_INTEGRITY_REJECTION',
                    'trigger_codes': [], 'model_attempts': 0, 'finding_count': 0,
                    'suppressed_count': 0, 'hint_staged': False}
        else:
            kwargs = {'prepare': prepare} if prepare is not None else {}
            phase_started = perf_counter()
            try:
                advisory, diag = semantic(state, config=config, general=general, fast_path=fast_path,
                                          settings=settings, budget=budget, reviewer=reviewer,
                                          allow_live_model=allow_live_model, **kwargs)
            finally:
                timings['semantic_stage_ms'] = round((perf_counter() - phase_started) * 1000, 3)
            if diag is None:
                return {'reflection_advisory': None}, False
    except Exception:
        # Optional audit/semantic failures leave the verified native path intact.
        reviews = None
        repair = False
        advisory = None
        diag = {'schema_version': 'reflection.v1', 'mode': mode,
                'execution': 'unavailable', 'reason': 'REFLECTION_STAGE_UNAVAILABLE',
                'trigger_codes': [], 'model_attempts': 0, 'finding_count': 0,
                'suppressed_count': 0, 'hint_staged': False}
    diag = {**diag, 'decision': 'REPAIR' if reviews is not None else 'ADVISORY' if advisory else 'PASS',
            'elapsed_ms': round((perf_counter() - started) * 1000, 3)}
    if timings:
        diag['phase_timings_ms'] = timings
    if audit is not None:
        diag['integrity'] = audit
    status = 'completed' if repair or reviews is not None or diag['execution'] == 'reviewed' else 'skipped'
    report = record_stage(state, 'reflection_stage', status, diag['reason'])
    report['reflection'] = diag
    # The repair decision is per graph invocation, not a persistent model hint.
    if repair:
        report['reflection_repair_attempted'] = True
        report['reflection_repair'] = dict(audit)
    update = {'reflection_advisory': advisory, 'workflow_report': report}
    if reviews is not None:
        update['review_results'] = reviews
    return update, repair
