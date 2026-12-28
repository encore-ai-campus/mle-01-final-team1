"""Preserve comparable conservative estimates without claiming complete coverage.

A public contract-facts lookup can complete with zero facts and a partial
outcome. That is not a failed Fund computation, nor proof of a refund amount.
"""
from agent.consultation.scope import SWITCH_WARNING, ASSUMED_SWITCH_WARNING, SWITCH_MARKER

from ..tools.comparison import core_gaps

_INCOMPLETE_FACTS = 'FACTS_INCOMPLETE_OR_AMBIGUOUS'
_TERMINATION_FIELD = 'early_termination_terms'
_FOUND_RECORD_NOTES = ('DIRECT_GRAPH_PROPERTY_EVIDENCE_REFS', 'SEARCH_SELF_RECOVERY_NO_ALTERNATIVE',
                       'SEARCH_SELF_RECOVERY_NO_GAIN')
_EMPTY_COUNTS = (
    'candidate_limit', 'retrieved_count', 'reviewed_count', 'selected_count',
    'unknown_filter_count', 'excluded_count', 'fact_count',
)


def _unavailable_termination_facts(task, observation, output):
    """Only an accepted public termination-terms lookup without those terms is eligible.

    Either nothing was found, or exactly the named public record was found
    with every requested field except the personal termination terms, which
    the public catalog can never verify.

    SearchEngine normalizes a missing target/field to ``partial`` even when
    the underlying retriever returned ``no_match``. Inspect the normalized
    envelope rather than treating every partial search as a negative result.
    Conflicting, dropped, unverified or other-record facts and other warning
    categories stay outside this exception. Never infer that a real refund equals principal.
    """
    spec = task.get('search_spec') or {}
    targets = spec.get('targets') or []
    if (task.get('agent') != 'product' or spec.get('mode') != 'facts'
            or _TERMINATION_FIELD not in (spec.get('fact_fields') or [])
            or not targets or any(t.get('kind') not in {'product_name', 'product_id'} for t in targets)
            or observation.get('agent') != 'product' or observation.get('mode') != 'facts'
            or observation.get('outcome') not in {'no_match', 'partial'}
            or output.get('status') != 'completed'):
        return False
    data = output.get('data') or {}
    meta = data.get('search_meta') or {}
    facts = data.get('facts')
    if (data.get('mode') != 'facts' or meta.get('outcome') != observation['outcome']
            or data.get('candidates') != [] or output.get('needed_fields') != []
            or not isinstance(facts, list)):
        return False
    if facts:
        # The record was identified but the public catalog cannot verify a
        # personal contract field (search validation rejects it by rule), so
        # the actual termination terms remain exactly as unknown as above.
        if (observation['outcome'] != 'partial'
                or not _public_record_without_personal_terms(spec, targets, facts, output)
                or any(type(meta.get(k)) is not int or meta[k] != (len(facts) if k == 'fact_count' else 0)
                       for k in _EMPTY_COUNTS)):
            return False
    elif (output.get('evidence_refs') != []
            or any(type(meta.get(k)) is not int or meta[k] != 0 for k in _EMPTY_COUNTS)):
        return False
    warnings = output.get('warnings')
    # A found record may carry the retriever's evidence-provenance marker.
    allowed = {_INCOMPLETE_FACTS, *(_FOUND_RECORD_NOTES if facts else ())}
    if not isinstance(warnings, list) or any(w not in allowed for w in warnings):
        return False
    return (observation['outcome'] == 'no_match' and not facts) or _INCOMPLETE_FACTS in warnings


def _public_record_without_personal_terms(spec, targets, facts, output):
    """One verified catalog record per target; only personal contract fields missing."""
    from agent.contracts.retrieval import fact_matches_target
    from agent.node_agents.search.validation import PERSONAL_CONTRACT_FIELDS
    if any(not isinstance(f, dict) or f.get('status') != 'verified' or f.get('source_kind') != 'catalog'
           or f.get('value') is None or not isinstance(f.get('evidence_ref'), str) or not f['evidence_ref']
           for f in facts):
        return False
    requested = set(spec.get('fact_fields') or [])
    for target in targets:
        matching = [f for f in facts if fact_matches_target(target, f)]
        if len({(f['entity_ref'].get('kind'), f['entity_ref'].get('id')) for f in matching}) != 1:
            return False
        missing = requested - {f.get('field') for f in matching}
        if _TERMINATION_FIELD not in missing or not missing <= PERSONAL_CONTRACT_FIELDS:
            return False
    if any(not any(fact_matches_target(t, f) for t in targets) for f in facts):
        return False
    refs = output.get('evidence_refs')
    return isinstance(refs, list) and bool(refs) and {f['evidence_ref'] for f in facts} <= set(refs)


def _optional(resolved):
    return getattr(resolved, 'optional', frozenset())


def _comparable_core(resolved, comparison, hierarchy):
    """Validated identities and rows, with every gap outside the core comparison."""
    synthesis = hierarchy['synthesis']
    if (synthesis.get('native_contract') != 'validated'
            or comparison.get('kind') != 'scenario'
            or comparison.get('status') != 'comparable_metrics'
            or not comparison.get('rows') or core_gaps(resolved)
            or any(core_gaps(b, _optional(resolved)) or any(
                set(b.get(field) or ()) - _optional(resolved)
                for field in ('unaccepted_task_ids', 'missing_task_ids', 'unusable_task_ids'))
                for b in hierarchy['branches'])):
        return False
    return True


def _core_outcome_gaps(resolved):
    return [o for o in resolved.outcomes if o.get('outcome') != 'found'
            and o.get('source_task_id') not in _optional(resolved)]


def has_optional_gaps(resolved):
    optional = _optional(resolved)
    return bool(optional & {*resolved.blocked, *(o['task_id'] for o in resolved.omissions),
                            *(o.get('source_task_id') for o in resolved.outcomes if o.get('outcome') != 'found')})


def only_optional_gaps(resolved, comparison, hierarchy):
    """Every strategy result is present; only a supplementary lookup came back short."""
    return bool(_optional(resolved) and _comparable_core(resolved, comparison, hierarchy)
                and not _core_outcome_gaps(resolved))


def allows_conditional_comparison(state, resolved, comparison, hierarchy):
    if not _comparable_core(resolved, comparison, hierarchy):
        return False
    # Keep native metric compatibility and identity/acceptance requirements.
    # Only the narrow public termination-facts availability gap can be covered.
    gaps = _core_outcome_gaps(resolved)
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
            # An explicit hypothetical rate makes the public terms query independent.
            # Match only the unique missing terms lookup within this same strategy.
            sid = tasks.get(tid, {}).get('scenario_id')
            if (sid and sid == cell['metric'].get('scenario_id')
                    and tasks[tid].get('agent') == 'fund'
                    and str(tasks[tid].get('objective', '')).startswith(SWITCH_MARKER)
                    and ASSUMED_SWITCH_WARNING in out.get('warnings', [])):
                same = {dep for dep in gap_ids if tasks[dep].get('scenario_id') == sid}
                if len(same) == 1:
                    covered.update(same)
    return covered == gap_ids
