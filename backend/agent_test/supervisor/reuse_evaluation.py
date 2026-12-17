"""Version 7.3 oracle adapter. No golden-set rewrites or runtime influence."""
from collections import Counter
from itertools import combinations

VERSION = 'agent_eval.v7_3_semantic_reuse'
RUNTIME_VERSION = 'strict_v7_3_semantic_reuse'


def primary_alternatives(gold):
    """The first call must select all top-level purposes; extras may be resolved."""
    out = []
    for alternative in gold:
        base = [key for key in alternative if '@' not in key]
        extra = [key for key in alternative if '@' in key]
        for n in range(len(extra) + 1):
            out.extend(base + list(group) for group in combinations(extra, n))
    return out


def reuse_expectations(gold, raw_keys, observation):
    """Derive residual oracle from independently expected *final* identities.

    Trust neither an arbitrary call count nor the selector's own necessity
    flag. Compare validated canonical first-stage identities to the oracle and
    to the observed raw model IDs, then derive the missing template identities.
    """
    if not isinstance(observation, dict) or not isinstance(raw_keys, list):
        return None
    keys = observation.get('primary_keys')
    pruned = observation.get('pruned_ids', [])
    if (not isinstance(keys, list) or not isinstance(pruned, list)
            or not all(isinstance(x, str) for x in keys + pruned + raw_keys)
            or any('@' in key for key in raw_keys)
            or any(tid != 'product_search' for tid in pruned)
            or len(keys) != len(set(keys))
            or Counter(raw_keys) != Counter([key.split('@', 1)[0] for key in keys] + pruned)):
        return None
    matching = []
    for alt in gold:
        base = [x for x in alt if '@' not in x]
        if Counter(x for x in keys if '@' not in x) != Counter(base):
            continue
        if Counter(keys) - Counter(alt):
            continue
        matching.append([x for x in alt if x not in keys])
    if not matching:
        return None
    if [] in matching:
        matching = [[]]  # at least one complete expected alternative already exists
    if any(any('@' not in key for key in alt) for alt in matching):
        return None
    return {'primary_keys': keys, 'remaining': matching, 'needs_additional': bool(matching[0])}


def first_ids_match(gold, raw_keys, observation):
    """Raw first-call classification metric: ignores branch placement by design."""
    if not isinstance(raw_keys, list) or not all(isinstance(x, str) for x in raw_keys):
        return False
    pruned = (observation or {}).get('pruned_ids', [])
    if not isinstance(pruned, list) or any(x != 'product_search' for x in pruned):
        return False
    ids = Counter(raw_keys)
    if Counter(pruned) - ids:
        return False
    ids.subtract(pruned)
    ids = +ids
    return any(ids == Counter(key.split('@', 1)[0] for key in alt) for alt in primary_alternatives(gold))
