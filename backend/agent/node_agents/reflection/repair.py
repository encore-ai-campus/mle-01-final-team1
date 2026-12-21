"""Deterministic admission for the EXISTING same-plan review retry.

A model finding is never a repair signal. An explicit native reference omission
nominates a current accepted result; the same structural validators used by
Collector must independently reject it. No new search, calculation or LLM is
performed here. Only the existing review verdicts may be updated.
"""
from __future__ import annotations

from copy import deepcopy

from .context import obj, rows, text

# These are existing resolver integrity codes, not semantic gaps, missing user
# data, unsupported comparisons, or legitimately unknown disclosure conditions.
# A code alone is NEVER sufficient to reject a task or authorize a retry.
INTEGRITY_SIGNALS = frozenset({
    'INVALID_CANDIDATE', 'INVALID_OR_NONRECOMMENDABLE_CANDIDATE',
    'FACT_EVIDENCE_MISSING', 'FACT_EVIDENCE_MISMATCH', 'RATE_OPTION_EVIDENCE_MISMATCH',
    'UNSUPPORTED_FUND_SCHEMA', 'INVALID_FUND_METRIC', 'FUND_METRIC_VALUE_MISMATCH',
    'FUND_METRIC_DATE_MISMATCH', 'FUND_FEASIBILITY_MISMATCH', 'FUND_AMOUNT_BASIS_MISMATCH',
    'INVALID_SERIES', 'SERIES_METADATA_MISMATCH', 'INVALID_FUND_DESCRIPTOR',
    'DESCRIPTOR_METADATA_MISMATCH', 'UNVERIFIED_METRIC_CANDIDATE_REFERENCE',
})


def _summary(status, *, candidates=0, confirmed=0, affected=0, codes=()):
    # Only fixed server codes and counters; never log raw evidence, amounts or
    # validator messages (the existing acceptance records own those messages).
    return {'status': status, 'candidate_count': candidates, 'confirmed_count': confirmed,
            'affected_count': affected, 'signal_codes': sorted(set(codes))}


def _structural_issues(state, task, output):
    """Same structural checks as native run_acceptance, without Fund replay.

    A provider or optional verifier exception is not a confirmed contradiction.
    Actual replay is still performed by Collector after any authorized retry.
    """
    from agent.nodes.review_common import search_issues, fund_issues
    if task['agent'] in ('product', 'policy'):
        return search_issues(output)
    if task['agent'] == 'fund':
        return fund_issues(state, task, output)
    return []


def _can_retry(state, budget, roots, affected, *, concurrency, capacity_check):
    from agent.graph.control import review_replan_tasks
    plan = state['execution_plan']
    report = obj(state.get('workflow_report'))
    if (report.get('connection_failure') or report.get('reflection_repair_attempted')
            or plan.get('review_retry_count', 0) >= 1
            or any(r.get('reason') == 'review_rejected' for r in rows(report.get('replans'))
                   if isinstance(r, dict))):
        return 'REVIEW_RETRY_LIMIT'
    # Do not attach an unrelated previously rejected task to this new route.
    if review_replan_tasks(state):
        return 'PREEXISTING_REVIEW_REJECTION'
    # The optional repair must not reopen an unresolved question or a permanently
    # failed/skipped descendant. The existing normal retry policy is unchanged.
    if any(t.get('status') != 'completed' for t in affected):
        return 'NONTERMINAL_OR_UNAVAILABLE_DEPENDENT'
    if budget is None:
        return 'NO_REQUEST_BUDGET'
    # Production has a protected answer reserve. Do not take optional repair work
    # when the operator disabled it; actual calls remain atomically budgeted.
    reserve_seconds, reserve_calls = budget.reserved_for('work')
    if reserve_seconds < 1 or reserve_calls < 1:
        return 'FINAL_ADVICE_RESERVE'
    if not capacity_check(budget, plan, roots, concurrency=concurrency):
        return 'FINAL_ADVICE_RESERVE'
    return None


def evaluate_repair(state, resolved, *, mode, fixed_plan_retries, budget=None,
                    concurrency=4, validate=None, capacity_check=None):
    """Return (review_updates_or_None, retry_allowed, sanitized diagnostics).

    Never trust a model, advisory, arbitrary task ID, or the omission code
    alone. Preserve the original State. Only current completed, previously
    accepted results with native structural rejection are eligible. On an
    exhausted retry, keep the rejection for that result and its dependents so
    the ordinary resolver/Output Guard deliver only surviving verified results.
    Shadow mode only records what would have happened.
    """
    if mode not in ('active', 'shadow') or not fixed_plan_retries:
        return None, False, _summary('not_applicable')
    try:
        from agent.graph.fixed_retry import affected_tasks, retry_capacity
        from agent.nodes.review_common import current_result, acceptance_passed, verdict

        plan = obj(state.get('execution_plan'))
        tasks = rows(plan.get('tasks'))
        results = obj(state.get('agent_results'))
        previous = obj(state.get('review_results'))
        accepted = obj(getattr(resolved, 'accepted', None))
        if (not tasks or not accepted or type(plan.get('revision')) is not int
                or any(not isinstance(t, dict) or not text(t.get('task_id')) for t in tasks)
                or len({t['task_id'] for t in tasks}) != len(tasks)):
            return None, False, _summary('not_applicable')
        by_id = {t['task_id']: t for t in tasks}
        nominated = {}
        for row in rows(getattr(resolved, 'omissions', None)):
            if not isinstance(row, dict):
                continue
            tid, code = row.get('task_id'), row.get('code')
            if isinstance(tid, str) and tid in accepted and tid in by_id and code in INTEGRITY_SIGNALS:
                nominated.setdefault(tid, set()).add(code)
        if not nominated:
            return None, False, _summary('no_integrity_signal')
        all_codes = set().union(*nominated.values())
        confirmed = {}
        check = validate or _structural_issues
        for tid, task in by_id.items():
            if tid not in nominated:
                continue
            output = results.get(tid)
            # Never repair stale envelopes, rejected tasks, normal partial
            # calculations, or a result not actually used by the native resolver.
            if (not current_result(task, output, plan['revision'])
                    or not acceptance_passed(previous.get(tid), task.get('run_id'))
                    or accepted.get(tid) != output
                    or obj(output.get('data')).get('partial_calculation')):
                continue
            if any(dep not in by_id or not current_result(by_id[dep], results.get(dep), plan['revision'])
                   or not acceptance_passed(previous.get(dep), by_id[dep].get('run_id'))
                   for dep in task.get('depends_on', [])):
                continue
            try:
                # Validators are server-owned, read-only, and shared with Acceptance.
                errors = check(state, task, output)
            except Exception:
                continue  # A failed optional validator is not a rejection.
            if (isinstance(errors, list) and errors
                    and all(text(e) for e in errors)):
                confirmed[tid] = verdict('revise', errors)
        if not confirmed:
            return None, False, _summary('not_confirmed', candidates=len(nominated), codes=all_codes)
        roots = list(confirmed)
        affected = affected_tasks(plan, roots)
        # Compute all decisions before writing anything. This keeps failed
        # capacity/closure checks from half-changing the accepted State.
        try:
            denial = _can_retry(state, budget, roots, affected, concurrency=concurrency,
                                capacity_check=capacity_check or retry_capacity)
        except Exception:
            denial = 'RETRY_ADMISSION_UNAVAILABLE'
        diagnostic = _summary('retry_admitted' if denial is None else 'confirmed_no_retry',
                              candidates=len(nominated), confirmed=len(roots),
                              affected=len(affected), codes=all_codes)
        if denial:
            diagnostic['reason'] = denial
        if mode == 'shadow':
            diagnostic['would_retry'] = denial is None
            diagnostic['status'] = 'shadow_confirmed'
            return None, False, diagnostic
        reviews = deepcopy(previous)
        for task in affected:
            tid = task['task_id']
            if tid in confirmed:
                reviews[tid] = {'target_run_id': task['run_id'], 'acceptance': confirmed[tid]}
            elif acceptance_passed(previous.get(tid), task.get('run_id')):
                # The existing native acceptance rule forbids consuming an
                # unaccepted dependency. Preserve unrelated review records.
                reviews[tid] = {'target_run_id': task['run_id'],
                                'acceptance': verdict('needs_check', ['필수 선행 결과가 수락되지 않았습니다.'])}
        return reviews, denial is None, diagnostic
    except Exception:
        # The optional audit must never make a normal consultation fail.
        return None, False, _summary('audit_unavailable')
