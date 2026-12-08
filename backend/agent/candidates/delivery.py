"""Count-only diagnostics for the existing verified candidate delivery path.

No re-resolution, graph traversal, profile data or candidate contents are returned.
A missing/unrendered catalog is not proof that no candidates were verified.
"""
from collections.abc import Mapping

_SEARCH = frozenset({'product', 'policy'})
_TASK_STATUS = frozenset({'pending', 'running', 'completed', 'needs_input', 'failed', 'skipped'})
_OUTCOMES = frozenset({'found', 'partial', 'no_match', 'unsupported_scope', 'insufficient_input', 'error', 'unknown'})
_REVIEW_STATUS = frozenset({'passed', 'revise', 'failed', 'needs_check', 'skipped', 'pending'})


def _obj(value):
    return value if isinstance(value, Mapping) else {}


def _rows(value):
    return [x for x in value if isinstance(x, Mapping)] if isinstance(value, list) else []


def _status(value, allowed):
    return value if isinstance(value, str) and value in allowed else None


def _belongs(row, task):
    ref = _obj(row.get('ref'))
    return (isinstance(task.get('run_id'), str) and bool(task['run_id'])
            and ref.get('source_task_id') == task.get('task_id')
            and ref.get('source_run_id') == task['run_id']
            and row.get('scenario_id') == task.get('scenario_id'))


def candidate_delivery_summary(result, response, status):
    """Count candidates from the current search run, not a historical/sibling run."""
    plan = _obj(result.get('execution_plan'))
    revision = plan.get('revision')
    outputs = _obj(result.get('agent_results'))
    reviews = _obj(result.get('review_results'))
    dashboard = _obj(response.get('dashboard'))
    has_catalog = status in ('completed', 'partial') and isinstance(dashboard.get('candidate_catalog'), list)
    cards = _rows(response.get('candidate_cards')) if status in ('completed', 'partial') else []
    catalog = _rows(dashboard.get('candidate_catalog')) if has_catalog else []
    summary = []
    for task in _rows(plan.get('tasks')):
        tid = task.get('task_id')
        agent = task.get('agent')
        if not isinstance(tid, str) or not isinstance(agent, str) or agent not in _SEARCH:
            continue
        out = _obj(outputs.get(tid))
        current = (isinstance(task.get('run_id'), str) and bool(task['run_id'])
                   and type(revision) is int and type(out.get('plan_revision')) is int
                   and out['plan_revision'] == revision and out.get('task_id') == tid
                   and out.get('run_id') == task['run_id'] and out.get('scenario_id') == task.get('scenario_id'))
        data = _obj(out.get('data')) if current else {}
        selected = len(_rows(data.get('candidates'))) if current and isinstance(data.get('candidates'), list) else None
        review = _obj(reviews.get(tid))
        reviewed = current and review.get('target_run_id') == task['run_id']
        mode = _status(data.get('mode'), {'recommendations', 'facts', 'mixed'})
        verified = sum(_belongs(c, task) for c in catalog) if has_catalog else None
        displayed = sum(_belongs(c, task) for c in cards)
        summary.append({'task_id': tid, 'agent': agent,
                        'status': _status(task.get('status'), _TASK_STATUS),
                        'mode': mode,
                        'search_outcome': _status(_obj(data.get('search_meta')).get('outcome'), _OUTCOMES),
                        'search_selected_count': selected,
                        'evidence_status': _status(_obj(review.get('evidence')).get('status'), _REVIEW_STATUS) if reviewed else None,
                        'reflection_status': _status(_obj(review.get('reflection')).get('status'), _REVIEW_STATUS) if reviewed else None,
                        'verified_catalog_count': verified,
                        'displayed_card_count': displayed})
    return summary


def display_reviewed_candidate(item, resolved, requested, retained_task_ids):
    """Keep the existing answer selection; also expose verified search candidates.

    Caller must supply an item emitted by resolve_state, after output validation.
    Do not promote raw AgentOutput, unreviewed search hits or unrelated facts.
    """
    if item.get('kind') != 'C':
        return False, False, False
    ref = item['payload']
    selected = ref in requested
    retained = selected or ref['source_task_id'] in retained_task_ids
    out = resolved.accepted.get(ref['source_task_id'])
    if retained:
        return True, selected, True
    # The resolver guarantees identity, current review, evidence, eligibility
    # and availability. Only recommendation-producing searches gain extra cards.
    if (_obj(out).get('run_id') == ref.get('source_run_id')
            and _obj(_obj(out).get('data')).get('mode') in ('recommendations', 'mixed')):
        return True, False, False
    return False, False, False
