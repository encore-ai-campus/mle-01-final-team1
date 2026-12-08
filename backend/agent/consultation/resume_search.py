"""Conservative same-session public search reuse. Never re-label old run IDs."""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from time import monotonic

TTL_SECONDS = 300


def fingerprint(task, payload):
    spec = payload.get('search_spec') or {}
    if (task.get('agent') not in ('product', 'policy') or task.get('scenario_id') is not None
            or task.get('depends_on') or spec.get('mode') != 'recommendations'
            or payload.get('revision_feedback')):
        return None
    # Search engine v35 consumes objective, projected profile, structured spec,
    # exact extra_answers, consultation_inputs, limits and upstream results. It
    # does not consume source_quotes and explicitly blanks user_query. Exclude
    # only those and the execution identity; include all other payload fields.
    # A delegated request is planned by the agent from user_query, so it is an input.
    excluded = ('run_id', 'plan_revision', 'source_quotes') + (() if spec.get('planning') == 'agent' else ('user_query',))
    try:
        body = {k: v for k, v in payload.items() if k not in excluded}
        body['as_of'] = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
        return sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str, allow_nan=False).encode()).hexdigest()
    except (TypeError, ValueError):
        return None


def snapshot(result):
    if result.get('scenario_state'):
        return None
    plan = result.get('execution_plan') or {}
    hashes = (result.get('workflow_report') or {}).get('search_input_hashes') or {}
    outputs = result.get('agent_results') or {}
    accepted = {}
    for task in plan.get('tasks', []):
        tid = task['task_id']; out = outputs.get(tid)
        if (task.get('agent') not in ('product', 'policy') or task.get('depends_on') or task.get('scenario_id') is not None
                or (task.get('search_spec') or {}).get('mode') != 'recommendations'
                or task.get('status') != 'completed' or not isinstance(out, dict)
                or out.get('status') != 'completed' or out.get('run_id') != task.get('run_id')
                or out.get('plan_revision') != plan.get('revision') or not hashes.get(tid)
                or (out.get('data') or {}).get('facts')):
            continue
        accepted[tid] = {'hash': hashes[tid], 'output': deepcopy(out)}
    return {'saved_at': monotonic(), 'revision': plan.get('revision'), 'results': accepted} if accepted else None


def restore(saved, state, done, old_context, new_context):
    """Only a fully answered task-scoped clarification, no shared inputs changed."""
    if not saved or state.get('scenario_state') or not done or any(q.get('status') == 'pending' for q in state.get('pending_input', [])):
        return
    if monotonic() - saved['saved_at'] >= TTL_SECONDS or saved['revision'] != (state.get('execution_plan') or {}).get('revision'):
        return
    questions = [q for q in state.get('pending_input', []) if q.get('id') in done]
    if not questions or any(q.get('target') in ('profile', 'supervisor') or q.get('scenario_id') is not None for q in questions):
        return
    if (old_context or {}).get('facts', {}) != new_context.get('facts', {}):
        return
    state['agent_results'] = {tid: deepcopy(entry['output']) for tid, entry in saved['results'].items()}
    new_context['resume_search'] = {'saved_at': saved['saved_at'], 'revision': saved['revision'],
                                    'hashes': {tid: entry['hash'] for tid, entry in saved['results'].items()}}


def validate_resume(state, plan, registry, build_input):
    """Rebuild the current authoritative projected input; mismatch means re-run."""
    results = deepcopy(state.get('agent_results') or {})
    resume = (state.get('consultation_context') or {}).get('resume_search')
    if not resume:
        return results, []
    reused = []
    from agent.graph.control import is_current_result, candidate_issue
    current = {t['task_id']: t for t in plan.get('tasks', [])}
    for tid, sig in resume['hashes'].items():
        task = current.get(tid); out = results.get(tid)
        try:
            if (monotonic() - resume['saved_at'] >= TTL_SECONDS or resume['revision'] != plan['revision']
                    or not task or task.get('status') != 'completed' or not is_current_result(out, task, plan['revision'])
                    or candidate_issue(task, out) is not None):
                raise ValueError('stale search')
            if fingerprint(task, build_input(registry[task['agent']], state, task)) != sig:
                raise ValueError('changed input')
            reused.append(tid)
        except Exception:
            results.pop(tid, None)
    return results, reused
