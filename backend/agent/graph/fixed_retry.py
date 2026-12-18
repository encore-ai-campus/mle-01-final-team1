"""Parent-owned same-plan retries. No semantic decisions or new task creation.

Retry only explicit current failures that can benefit from re-execution, and
review rejections. Missing user input, invalid adapter inputs, budget denials,
provider failures already handled by specialists, and independent blocked tasks
are not blind-retry requests. Preserve unrelated accepted runs.
"""
from __future__ import annotations
from copy import deepcopy


def retry_roots(state, reason):
    from agent.graph.control import review_replan_tasks
    if reason == 'review_rejected':
        return review_replan_tasks(state)
    if reason != 'execution_blocked':
        raise ValueError('UNKNOWN_FIXED_RETRY_REASON')
    results = state.get('agent_results') or {}
    diagnostics = (state.get('workflow_report') or {}).get('tasks') or {}
    return [t['task_id'] for t in (state.get('execution_plan') or {}).get('tasks', [])
            if t.get('status') == 'failed' and t.get('run_id')
            and (diagnostics.get(t['task_id'], {}).get('reason') == 'missing_or_duplicate_current_result'
                 or 'INVALID_AGENT_OUTPUT' in (results.get(t['task_id']) or {}).get('warnings', []))]


def affected_tasks(plan, roots):
    """Return transitive dependency closure in plan order, including skipped tasks."""
    tasks = plan['tasks']
    affected = set(roots)
    if not affected or affected - {t['task_id'] for t in tasks}:
        raise ValueError('INVALID_FIXED_RETRY_ROOTS')
    while True:
        expanded = affected | {t['task_id'] for t in tasks if affected.intersection(t['depends_on'])}
        if expanded == affected:
            return [t for t in tasks if t['task_id'] in affected]
        affected = expanded


def retry_capacity(budget, plan, roots, *, concurrency=4):
    """Estimate only affected runs. Unknown costs are not invented; actual calls
    still use the atomic budget. Time is summed by conservative parallel batches
    in topological waves, not by the total time already spent on the consultation.
    """
    tasks = affected_tasks(plan, roots)
    observed = budget.report().get('task_costs', {})
    pending = {t['task_id']: t for t in tasks}
    seconds = 0.0
    calls = 0
    for t in tasks:
        calls += observed.get(t.get('run_id'), {}).get('llm_calls', 0)
    while pending:
        ready = [t for t in pending.values() if not set(t['depends_on']).intersection(pending)]
        if not ready:
            raise ValueError('FIXED_RETRY_CYCLE')
        # Unknown prior duration (not run yet) gets no fabricated estimate.
        times = [observed.get(t.get('run_id'), {}).get('elapsed_ms', 0) / 1000 for t in ready]
        width = max(1, concurrency)
        seconds += sum(max(times[i:i + width], default=0) for i in range(0, len(times), width))
        for t in ready:
            pending.pop(t['task_id'])
    return budget.can_work(min_seconds=max(1, seconds), min_calls=calls)


def reset_for_retry(state, roots, reason):
    """Immutable plan/signature/revision; reset only selected roots and descendants.
    The normal Dispatcher, acceptance and candidate expansion still run.
    """
    from agent.graph.control import archive_review_feedback
    if reason not in ('execution_blocked', 'review_rejected'):
        raise ValueError('UNKNOWN_FIXED_RETRY_REASON')
    if not set(roots) <= set(retry_roots(state, reason)):
        raise ValueError('FIXED_RETRY_NOT_AUTHORIZED')
    plan = deepcopy(state['execution_plan'])
    affected = affected_tasks(plan, roots)
    ids = {t['task_id'] for t in affected}
    old_results, old_reviews = state.get('agent_results') or {}, state.get('review_results') or {}
    results = {k: deepcopy(v) for k, v in old_results.items() if k not in ids}
    reviews = {k: deepcopy(v) for k, v in old_reviews.items() if k not in ids}
    archived = archive_review_feedback(old_results, old_reviews, results, state.get('superseded_results') or {})
    old_runs = {t['task_id']: t.get('run_id') for t in affected}
    for t in affected:
        t.update(status='pending', run_id=None)
    if reason == 'review_rejected':
        if plan.get('review_retry_count', 0) >= 1:
            raise ValueError('FIXED_REVIEW_RETRY_LIMIT')
        plan['review_retry_count'] = plan.get('review_retry_count', 0) + 1
    return {'execution_plan': plan, 'agent_results': results, 'review_results': reviews,
            'superseded_results': archived, 'phase': 'executing'}, old_runs
