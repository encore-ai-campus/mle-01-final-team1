"""v7.6: all semantic IDs selected before template input extraction.

Independent gold IDs remain unchanged. No second semantic selection is legal.
Receipts describe deterministic operations, not semantic slot accuracy.
"""
from collections import Counter

VERSION = 'agent_eval.v7_6_stability'
RUNTIME_VERSION = 'strict_v7_6_stability'


def extraction_expectation(raw_keys, observation, *, question=None):
    if not isinstance(raw_keys, list) or not all(isinstance(x, str) and '@' not in x for x in raw_keys):
        return None
    if len(raw_keys) != len(set(raw_keys)) or not isinstance(observation, dict):
        return None
    requested, skipped = observation.get('requested_ids'), observation.get('skipped')
    control, reason = observation.get('control_required'), observation.get('skip_reason')
    if (not isinstance(requested, list) or not all(isinstance(x, str) for x in requested)
            or not isinstance(skipped, dict) or Counter(requested + list(skipped)) != Counter(raw_keys)
            or type(control) is not bool or observation.get('additional_required') is not False
            or type(observation.get('slots_validated')) is not bool):
        return None
    if control:
        return 1 if requested == raw_keys and not skipped and reason == '' else None
    if requested:
        return None
    if reason == 'nonexecuting_route':
        return 0 if not raw_keys and not skipped else None
    if len(raw_keys) != 1 or skipped != {raw_keys[0]: reason}:
        return None
    if reason == 'exact_historical_lookup':
        from agent.supervisor.engine.decision.structured_decision import historical_lookup
        return 0 if (observation['slots_validated'] is True and isinstance(question, str)
                     and historical_lookup(raw_keys[0], question)) else None
    if reason != 'exact_native_parser':
        return None
    from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
    from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS
    return 0 if raw_keys[0] in CALCULATIONS or raw_keys[0] in LOOKUPS else None


def raw_ids_match(gold, raw_keys):
    return (isinstance(raw_keys, list) and all(isinstance(x, str) for x in raw_keys)
            and any(Counter(raw_keys) == Counter(k.split('@', 1)[0] for k in alt) for alt in gold))


def reuse_expectations(gold, raw_keys, observation):
    """Validate complete server-bound selection against gold; no residual oracle.

    Raw classifier accuracy is reported separately, without credit for pruning.
    The inclusion receipt must match registered relations and identical scopes.
    Exact replacement-search suppression retains the existing v7.3 proof rule.
    """
    if not isinstance(observation, dict) or not isinstance(raw_keys, list):
        return None
    keys, pruned = observation.get('primary_keys'), observation.get('pruned_ids')
    ranges, proofs = observation.get('scope_ranges'), observation.get('inclusion_proofs')
    if (not isinstance(keys, list) or not isinstance(pruned, list) or not isinstance(ranges, dict)
            or not isinstance(proofs, list) or observation.get('additional_required') is not False
            or not all(isinstance(x, str) for x in keys + pruned + raw_keys)
            or len(raw_keys) != len(set(raw_keys)) or len(keys) != len(set(keys))
            or Counter(raw_keys) != Counter([k.split('@', 1)[0] for k in keys] + pruned)
            or set(ranges) != set(raw_keys)):
        return None
    if any(not isinstance(r, list) or len(r) != 2 or any(type(i) is not int for i in r)
           or not 0 <= r[0] <= r[1] for r in ranges.values()):
        return None
    from agent.supervisor.engine.decision.template_inclusion import INCLUDED, DEPENDENT_PAIRS, connected_range
    proven = set()
    retained = {k.split('@', 1)[0] for k in keys}
    for proof in proofs:
        if not isinstance(proof, dict) or not {'owner', 'child', 'reason'} <= set(proof):
            return None
        owner, child = proof['owner'], proof['child']
        if (not isinstance(owner, str) or not isinstance(child, str) or owner not in retained
                or child not in pruned or child in proven or child not in INCLUDED.get(owner, ())):
            return None
        pair = (owner, child)
        if proof['reason'] == 'registered_same_scope':
            if set(proof) != {'owner', 'child', 'reason'} or pair in DEPENDENT_PAIRS or ranges[owner] != ranges[child]:
                return None
        elif proof['reason'] == 'registered_dependent_scope':
            if (set(proof) != {'owner', 'child', 'reason', 'merged_scope'} or pair not in DEPENDENT_PAIRS
                    or not isinstance(proof['merged_scope'], list)
                    or proof['merged_scope'] != connected_range(ranges[owner], ranges[child])):
                return None
        else:
            return None
        proven.add(child)
    if set(pruned) - proven - {'product_search'}:
        return None
    if not any(Counter(keys) == Counter(alt) for alt in gold):
        return None
    return {'primary_keys': keys, 'remaining': [[]], 'needs_additional': False}


def slot_presence(tid, raw):
    """Shape-only diagnostics for an extraction that fails before final binding."""
    def safe_span(value):
        if isinstance(value, dict) and type(value.get('start')) is int and type(value.get('end')) is int:
            return [value['start'], value['end']]
        return None
    ref = raw.get('reference')
    kind = ref.get('kind') if isinstance(ref, dict) else None
    valid = ('none', 'current_contract', 'active_consultation', 'historical_required', 'historical_optional')
    info = raw.get('info')
    return {'template_id': tid, 'scope': safe_span(raw.get('scope')),
            'reference_kind': kind if kind in valid else None,
            'reference_evidence': safe_span(ref.get('evidence')) if isinstance(ref, dict) else None,
            'constraint_count': len(raw['constraints']) if isinstance(raw.get('constraints'), list) else None,
            'catalog_field_presence': {k: bool(info[k]) for k in ('targets', 'product_types', 'institution_name', 'aspects', 'requested_limit') if k in info}
            if isinstance(info, dict) else {}}
