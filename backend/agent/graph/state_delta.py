"""Per-node state change summary for evaluation logs.

Every registered top-level node is wrapped once (see build_workflow). The summary
says which MainState fields the node wrote and how the plan, task statuses,
agent results, reviews and pending questions changed, so a log reader can follow
"what each node did and why" without the raw state. Only machine tokens are kept:
field names, task IDs, statuses, revision numbers, reason/warning codes. No user
text, amounts, queries or model output is copied.
"""
from __future__ import annotations

from collections.abc import Mapping
from functools import wraps
import re

_CODE = re.compile(r'^[A-Z][A-Z0-9_:]{2,80}$')
_LIMIT = 24


def _map(value):
    return value if isinstance(value, Mapping) else {}


def _tasks(plan):
    return {t['task_id']: t for t in _map(plan).get('tasks') or []
            if isinstance(t, Mapping) and isinstance(t.get('task_id'), str)}


def _codes(values):
    return [v for v in values or [] if isinstance(v, str) and _CODE.fullmatch(v)][:8]


def _result(out):
    out = _map(out)
    row = {'status': out.get('status')}
    codes = _codes(out.get('warnings'))
    fields = [f for f in out.get('needed_fields') or [] if isinstance(f, str)][:8]
    sources = sorted({i.get('source') for i in _map(out.get('data')).get('missing_requirements') or []
                      if isinstance(i, Mapping) and isinstance(i.get('source'), str)})
    if codes: row['codes'] = codes
    if fields: row['needed_fields'] = fields
    if sources: row['missing_sources'] = sources
    return row


def _update(result):
    update = result if isinstance(result, Mapping) else getattr(result, 'update', None)
    return update if isinstance(update, Mapping) else None


def summarize(state, update):
    """Compact delta between the node's input state and its returned update."""
    state, update = _map(state), _map(update)
    delta = {'writes': sorted(k for k in update if isinstance(k, str))[:_LIMIT]}
    if 'phase' in update and update.get('phase') != state.get('phase'):
        delta['phase'] = f"{state.get('phase')}→{update.get('phase')}"
    if 'execution_plan' in update:
        old_plan, new_plan = _map(state.get('execution_plan')), _map(update.get('execution_plan'))
        if old_plan.get('revision') != new_plan.get('revision'):
            delta['plan_revision'] = f"{old_plan.get('revision')}→{new_plan.get('revision')}"
        old, new = _tasks(old_plan), _tasks(new_plan)
        changes = {}
        for tid in list(dict.fromkeys([*old, *new])):
            before, after = old.get(tid, {}).get('status'), new.get(tid, {}).get('status')
            if tid not in new:
                changes[tid] = f'{before}→removed'
            elif tid not in old:
                changes[tid] = f'new:{after}'
            elif before != after or old[tid].get('run_id') != new[tid].get('run_id'):
                changes[tid] = f'{before}→{after}' + (' (rerun)' if before == after else '')
        if changes:
            delta['tasks'] = dict(list(changes.items())[:_LIMIT])
    for key, label in (('agent_results', 'results'), ('agent_outbox', 'results')):
        if key not in update:
            continue
        rows = update[key]
        items = rows.items() if isinstance(rows, Mapping) else ((_map(r).get('task_id'), r) for r in rows or [])
        before = _map(state.get('agent_results'))
        changed = {tid: _result(out) for tid, out in items if isinstance(tid, str)
                   and (_map(before.get(tid)).get('run_id') != _map(out).get('run_id')
                        or _map(before.get(tid)).get('status') != _map(out).get('status'))}
        if changed:
            delta.setdefault(label, {}).update(dict(list(changed.items())[:_LIMIT]))
    if 'review_results' in update:
        before = _map(state.get('review_results'))
        changed = {}
        for tid, review in _map(update.get('review_results')).items():
            review, old = _map(review), _map(before.get(tid))
            if not isinstance(tid, str) or review == old:
                continue
            row = {}
            for k in ('evidence', 'reflection'):  # only the review this node changed
                now = _map(review.get(k))
                if isinstance(now.get('status'), str) and now != _map(old.get(k)):
                    row[k] = now['status'] + (f" ({len(now['issues'])} issues)" if isinstance(now.get('issues'), list) and now['issues'] else '')
            if row:
                changed[tid] = row
        if changed:
            delta['reviews'] = dict(list(changed.items())[:_LIMIT])
    if 'pending_input' in update:
        questions = [q for q in update.get('pending_input') or [] if isinstance(q, Mapping)]
        delta['pending_input'] = {'count': len(questions), 'fields': sorted({f for q in questions for f in q.get('fields') or []
                                                                             if isinstance(f, str)})[:_LIMIT]}
    return delta


def with_state_delta(node, action):
    """Record the node's delta for the stage event it recorded in this update.

    Parallel task branches (task_runner) do not write the report; their outputs
    appear in the collector's delta. Behaviour and return value are unchanged.
    """
    @wraps(action)  # keeps the signature LangGraph inspects (e.g. a config parameter)
    def wrapped(state, *args, **kwargs):
        result = action(state, *args, **kwargs)
        update = _update(result)
        if update is None or node == 'task_runner':
            return result
        try:
            report = update.get('workflow_report')
            stages = _map(report).get('stages')
            before = len(_map(_map(state).get('workflow_report')).get('stages') or [])
            if isinstance(stages, list) and len(stages) > before and isinstance(report, dict):
                # Kept beside the stages (by index) so the stage contract itself is unchanged.
                deltas = report.setdefault('stage_deltas', [])
                if isinstance(deltas, list):
                    deltas.append({'index': len(stages) - 1, **summarize(state, update)})
        except Exception:  # logging must never change the consultation outcome
            pass
        return result
    return wrapped
