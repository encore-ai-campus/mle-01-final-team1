"""Adaptive, bounded, non-blocking semantic review before advice generation."""
from __future__ import annotations

import os
from copy import deepcopy
from time import perf_counter

from agent.graph.execution_policy import BudgetExceeded, budget_scope, current_budget, get_budget, measured

from .context import ProjectionUnavailable, detect_risks, project
from .contracts import InvalidReview, Settings, validate_review
from .consistency import budget_finding, merge_findings
from .reviewer import OpenAIReflectionModel, ReviewProviderError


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
    failure_code = None
    deterministic = None
    consistency = None
    model_verdict = None

    def finish(execution, reason, *, verdict=None, findings=0, suppressed=0, attached=False, size=None):
        diag = {'schema_version': 'reflection.v1', 'mode': mode, 'execution': execution,
                'reason': reason, 'trigger_codes': list(risks), 'model_attempts': attempts,
                'finding_count': findings, 'suppressed_count': suppressed, 'hint_applied': attached,
                'elapsed_ms': round((perf_counter() - start) * 1000, 3)}
        if verdict is not None:
            diag['verdict'] = verdict
        if usage:
            diag['usage'] = dict(usage)
        if failure_code is not None:
            diag['provider_failure'] = failure_code
        if consistency is not None:
            diag['consistency'] = dict(consistency)
        if model_verdict is not None:
            diag['model_verdict'] = model_verdict
        if size is not None:
            diag['advice_context_bytes'] = size
        return diag

    def publish(execution, reason, verdict, findings, suppressed=0):
        # An independent advisory is still optional. Context limits, shadow
        # mode and Final Advice's own authoritative validation remain unchanged.
        if mode == 'shadow' or not findings:
            return context, finish(execution, 'SHADOW_MODE' if mode == 'shadow' and execution == 'reviewed' else reason,
                                   verdict=verdict, findings=len(findings), suppressed=suppressed)
        if validate_context is None:
            return context, finish(execution, 'HINT_VALIDATOR_UNAVAILABLE' if execution == 'reviewed' else reason,
                                   verdict=verdict, findings=len(findings), suppressed=suppressed)
        candidate = {**context, 'reflection_review': {'schema_version': 'reflection.v1', 'findings': findings}}
        try:
            size = validate_context(candidate)
        except Exception:
            return context, finish(execution, 'HINT_CONTEXT_LIMIT' if execution == 'reviewed' else reason,
                                   verdict=verdict, findings=len(findings), suppressed=suppressed)
        return candidate, finish(execution, reason, verdict=verdict, findings=len(findings),
                                 suppressed=suppressed, attached=True, size=size)

    def skip(execution, reason):
        if deterministic is not None and execution in ('unavailable', 'budget_skipped'):
            # Preserve the independently proved advisory without masking a
            # provider failure or claiming a completed semantic review.
            consistency['added_without_model_finding'] = True
            return publish(execution, reason, 'possible_issue', [deterministic])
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
        # Independent proof is evaluated only on the existing admitted review
        # path; it cannot widen the gate, request another model call, or retry.
        try:
            deterministic = budget_finding(state, resolved, projection)
            if deterministic is not None:
                consistency = {'status': 'shared_monthly_budget_conflict', 'finding_count': 1}
        except Exception:
            consistency = {'status': 'unavailable', 'finding_count': 0}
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
            except BudgetExceeded:
                failure_code = 'BUDGET_DENIED'
                raise
            except TimeoutError:
                failure_code = 'TIMEOUT'
                raise
            except ReviewProviderError as exc:
                failure_code = str(exc) if str(exc) in (
                    'PROVIDER_RESPONSE_LIMIT', 'INVALID_PROVIDER_RESPONSE',
                    'INCOMPLETE_PROVIDER_RESPONSE', 'INVALID_PROVIDER_TOOL_CALL') else 'PROVIDER_ERROR'
                raise
            except Exception as exc:
                # Standard urllib wraps socket timeouts in URLError. Do not log
                # exception messages, URLs, credentials or provider response bodies.
                from urllib.error import HTTPError, URLError
                import json
                failure_code = ('HTTP_ERROR' if isinstance(exc, HTTPError) else
                                'TIMEOUT' if isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError) else
                                'NETWORK_ERROR' if isinstance(exc, URLError) else
                                'INVALID_PROVIDER_JSON' if isinstance(exc, json.JSONDecodeError) else 'PROVIDER_ERROR')
                raise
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
        if deterministic is not None:
            model_verdict = verdict
            findings, duplicates, dropped, added = merge_findings(deterministic, findings)
            suppressed += duplicates + dropped
            consistency['added_without_model_finding'] = added
            consistency['merged_duplicate_count'] = duplicates
            consistency['finding_limit_drop_count'] = dropped
            verdict = 'possible_issue'
        return publish('reviewed', 'REVIEW_COMPLETE', verdict, findings, suppressed)
    except Exception:
        # Optional service/configuration/telemetry failures must not block advice.
        return skip('unavailable', 'REFLECTION_UNAVAILABLE')
