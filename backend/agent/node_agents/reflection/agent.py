"""Adaptive, bounded, non-blocking semantic review before advice generation."""
from __future__ import annotations

import os
from copy import deepcopy
from time import perf_counter

from agent.graph.execution_policy import budget_scope, current_budget, get_budget, measured

from .context import ProjectionUnavailable, detect_risks, project
from .contracts import InvalidReview, Settings, validate_review
from .reviewer import OpenAIReflectionModel


def review_for_advice(state, resolved, context, *, config=None, validate_context=None,
                      settings=None, reviewer=None, budget=None, repair=False):
    """Return (context, diagnostics). No mutations of existing context or State.

    Reflection errors never propagate into Final Advice. The only allowed
    effect in active mode is an extra, validated advisory context key. Existing
    advice construction, status, acceptance, comparison and guard are untouched.
    """
    start = perf_counter()
    mode = 'unknown'
    risks = []
    attempts = 0
    usage = {}

    def finish(execution, reason, *, verdict=None, findings=0, suppressed=0, attached=False, size=None):
        diag = {'schema_version': 'reflection.v1', 'mode': mode, 'execution': execution,
                'reason': reason, 'trigger_codes': list(risks), 'model_attempts': attempts,
                'finding_count': findings, 'suppressed_count': suppressed, 'hint_applied': attached,
                'elapsed_ms': round((perf_counter() - start) * 1000, 3)}
        if verdict is not None:
            diag['verdict'] = verdict
        if usage:
            diag['usage'] = dict(usage)
        if size is not None:
            diag['advice_context_bytes'] = size
        return diag

    def skip(execution, reason):
        return context, finish(execution, reason)

    try:
        settings = settings or Settings.for_runtime()
        mode = settings.mode
        if mode == 'off':
            return context, None  # Exact legacy diagnostic/context behavior.
        if mode not in ('shadow', 'active'):
            return skip('unavailable', 'INVALID_MODE')
        if context.get('mode') == 'general' or getattr(resolved, 'general', False):
            return skip('not_applicable', 'GENERAL_ROUTE')
        if not getattr(resolved, 'accepted', None) or not getattr(resolved, 'items', None):
            return skip('not_applicable', 'NO_USABLE_REFERENCES')
        # The graph increments advice_attempts after the first composition.
        # Never pay for another review on Output Guard's repair path.
        if repair or (state.get('workflow_report') or {}).get('advice_attempts', 0):
            return skip('skipped', 'ADVICE_REPAIR')
        budget = budget if budget is not None else (get_budget(config) or current_budget())
        if budget is None:
            return skip('budget_skipped', 'NO_REQUEST_BUDGET')
        try:
            projection = project(state, resolved, context)
        except ProjectionUnavailable as exc:
            return skip('not_applicable', str(exc))
        risks = detect_risks(projection)
        if not risks:
            return skip('skipped', 'NO_ADDITIONAL_REVIEW_NEEDED')
        # Non-mutating admission check, then real atomic reservation via model_open.
        capacity = budget.planning_capacity()
        if (not budget.can_work(min_seconds=settings.timeout + 1, min_calls=1)
                or capacity['remaining_calls'] < 2
                or capacity['remaining_seconds'] < settings.timeout + 6):
            return skip('budget_skipped', 'FINAL_ADVICE_RESERVE')
        if reviewer is None:
            key = os.getenv('OPENAI_API_KEY', '').strip()
            if not settings.model or not key:
                return skip('unavailable', 'MODEL_NOT_CONFIGURED')
            reviewer = OpenAIReflectionModel(key, settings.model)
        with budget_scope(budget), measured(budget, 'reflection'):
            attempts = 1
            try:
                raw = reviewer.invoke(deepcopy(projection), list(risks), timeout=settings.timeout)
            finally:
                # Never copy arbitrary model output/exception text into diagnostics.
                native_usage = getattr(reviewer, 'usage', {})
                if isinstance(native_usage, dict):
                    usage = {k: native_usage[k] for k in ('input_tokens', 'output_tokens', 'total_tokens')
                             if type(native_usage.get(k)) is int and native_usage[k] >= 0}
            try:
                verdict, findings, suppressed = validate_review(raw, projection)
            except InvalidReview:
                return skip('unavailable', 'INVALID_REVIEW_OUTPUT')
        if mode == 'shadow' or not findings:
            return context, finish('reviewed', 'SHADOW_MODE' if mode == 'shadow' else 'REVIEW_COMPLETE',
                                   verdict=verdict, findings=len(findings), suppressed=suppressed)
        # Do not let optional hints consume the existing context limit. Never
        # mutate it in place, and do not change the original financial status.
        if validate_context is None:
            return context, finish('reviewed', 'HINT_VALIDATOR_UNAVAILABLE', verdict=verdict,
                                   findings=len(findings), suppressed=suppressed)
        candidate = {**context, 'reflection_review': {'schema_version': 'reflection.v1',
                                                     'findings': findings}}
        try:
            size = validate_context(candidate)
        except Exception:
            return context, finish('reviewed', 'HINT_CONTEXT_LIMIT', verdict=verdict,
                                   findings=len(findings), suppressed=suppressed)
        return candidate, finish('reviewed', 'REVIEW_COMPLETE', verdict=verdict,
                                 findings=len(findings), suppressed=suppressed, attached=True, size=size)
    except Exception:
        # Optional service/configuration/telemetry failures must not block advice.
        return skip('unavailable', 'REFLECTION_UNAVAILABLE')
