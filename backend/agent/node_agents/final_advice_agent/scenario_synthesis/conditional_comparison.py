"""Preserve comparable conservative estimates without claiming complete coverage.

A public contract-facts lookup can complete with zero facts and a partial
outcome. That is not a failed Fund computation, nor proof of a refund amount.
"""
from agent.consultation.scope import SWITCH_WARNING, ASSUMED_SWITCH_WARNING

_INCOMPLETE_FACTS = 'FACTS_INCOMPLETE_OR_AMBIGUOUS'
_EMPTY_COUNTS = (
    'candidate_limit', 'retrieved_count', 'reviewed_count', 'selected_count',
    'unknown_filter_count', 'excluded_count', 'fact_count',
)


def _unavailable_termination_facts(task, observation, output):
    """Only an accepted, empty public termination-terms lookup is eligible.

    SearchEngine normalizes a missing target/field to ``partial`` even when
    the underlying retriever returned ``no_match``. Inspect the normalized
    envelope rather than treating every partial search as a negative result.
    Conflicting, dropped, or nonempty facts and other warning categories stay
    outside this exception. Never infer that a real refund equals principal.
    """
    spec = task.get('search_spec') or {}
    targets = spec.get('targets') or []
    if (task.get('agent') != 'product' or spec.get('mode') != 'facts'
            or 'early_termination_terms' not in (spec.get('fact_fields') or [])
            or not targets or any(t.get('kind') not in {'product_name', 'product_id'} for t in targets)
            or observation.get('agent') != 'product' or observation.get('mode') != 'facts'
            or observation.get('outcome') not in {'no_match', 'partial'}
            or output.get('status') != 'completed'):
        return False
    data = output.get('data') or {}
    meta = data.get('search_meta') or {}
    if (data.get('mode') != 'facts' or meta.get('outcome') != observation['outcome']
            or data.get('facts') != [] or data.get('candidates') != []
            or output.get('evidence_refs') != [] or output.get('needed_fields') != []
            or any(type(meta.get(k)) is not int or meta[k] != 0 for k in _EMPTY_COUNTS)):
        return False
    warnings = output.get('warnings')
    if not isinstance(warnings, list) or any(w != _INCOMPLETE_FACTS for w in warnings):
        return False
    return observation['outcome'] == 'no_match' or _INCOMPLETE_FACTS in warnings


def allows_conditional_comparison(state, resolved, comparison, hierarchy):
    synthesis = hierarchy['synthesis']
    if (synthesis.get('native_contract') != 'validated'
            or comparison.get('kind') != 'scenario'
            or comparison.get('status') != 'comparable_metrics'
            or not comparison.get('rows') or resolved.blocked or resolved.omissions
            or any(b.get('blocked') or b.get('omissions') or b.get('unaccepted_task_ids')
                   or b.get('missing_task_ids') or b.get('unusable_task_ids')
                   for b in hierarchy['branches'])):
        return False
    # Keep native metric compatibility and identity/acceptance requirements.
    # Only the narrow public termination-facts availability gap can be covered.
    gaps = [o for o in resolved.outcomes if o.get('outcome') != 'found']
    if not gaps:
        return False
    tasks = {t['task_id']: t for t in (state.get('execution_plan') or {}).get('tasks', [])}
    gap_ids = {o['source_task_id'] for o in gaps}
    if any(not _unavailable_termination_facts(tasks.get(o['source_task_id'], {}), o,
                                               resolved.accepted.get(o['source_task_id'], {}))
           for o in gaps):
        return False

    def ancestors(tid):
        pending, seen = list(tasks.get(tid, {}).get('depends_on', [])), set()
        while pending:
            dep = pending.pop()
            if dep in seen:
                continue
            seen.add(dep)
            pending.extend(tasks.get(dep, {}).get('depends_on', []))
        return seen

    # The canonical Fund fallback owns the assumption. The native resolver has
    # already verified metric values, tool, run and scenario identity. Leave
    # branch coverage partial and overall ranking unauthorized.
    covered = set()
    for row in comparison['rows']:
        if row.get('tool') != 'calculate_strategy_assets':
            return False
        for cell in row['cells']:
            tid = cell['metric']['source_task_id']
            out = resolved.accepted.get(tid, {})
            if any(w in out.get('warnings', []) for w in (SWITCH_WARNING, ASSUMED_SWITCH_WARNING)):
                covered.update(gap_ids & ancestors(tid))
    return covered == gap_ids
