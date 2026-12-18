"""Versioned call observations for the optional split selector.

The golden set still scores the same final semantic IDs and safe-stop oracles.
Extraction is a separate role; its call contract checks the server's actual
preflight receipt and physical API attempts, not the correctness of each slot.
"""
from collections import Counter

VERSION = 'agent_eval.v7_4_split_extraction'
RUNTIME_VERSION = 'strict_v7_4_split_extraction'
EXTRACTION_STAGES = ('supervisor_extraction', 'supervisor_extraction_additions')
ADDITION_STAGES = ('supervisor_additions', 'supervisor_extraction_additions')
SKIP_REASONS = frozenset({'numeric_contract', 'control_no_catalog', 'core_duplicate', 'exact_lookup'})


def extraction_expectation(raw_keys, observation):
    """Return 0/1 for observed policy, None if the preflight is unobserved.

    Receipt is value-free. It must partition the actual raw IDs without
    duplicates; a model's self-reported 'not needed' is never an oracle.
    Runtime deterministic skip proofs are checked separately in regression tests.
    """
    if not isinstance(raw_keys, list) or not all(isinstance(x, str) and '@' not in x for x in raw_keys):
        return None
    if not isinstance(observation, dict):
        return None
    requested = observation.get('requested_ids')
    skipped = observation.get('skipped')
    if (not isinstance(requested, list) or not all(isinstance(x, str) for x in requested)
            or not isinstance(skipped, dict) or not all(isinstance(k, str) and isinstance(v, str) and v in SKIP_REASONS for k, v in skipped.items())
            or len(raw_keys) != len(set(raw_keys)) or Counter(requested + list(skipped)) != Counter(raw_keys)
            or type(observation.get('slots_validated')) is not bool
            or type(observation.get('additional_required')) is not bool):
        return None
    # Independently reject receipts that claim an impossible skip kind; the
    # raw text is deliberately not copied into the sanitized call observer.
    from agent.supervisor.engine.decision.info_contract import numeric_only
    from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS
    for tid, reason in skipped.items():
        if ((reason == 'numeric_contract' and not numeric_only(tid))
                or (reason == 'control_no_catalog' and tid not in {'general', 'profile_update', 'context_correction'})
                or (reason == 'core_duplicate' and tid != 'product_search')
                or (reason == 'exact_lookup' and tid not in LOOKUPS)):
            return None
    if any(numeric_only(tid) or tid in {'general', 'profile_update', 'context_correction'} for tid in requested):
        return None
    return int(bool(requested))
