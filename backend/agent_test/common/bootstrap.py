"""Validate the canonical golden pair for every evaluation target; no automatic imports."""
from __future__ import annotations
from .schema import AGENTS, load_cases


def initialize():
    """Compatibility entry point used by the menu, --init and --check (read only)."""
    results = {}
    for agent in AGENTS:
        try:
            results[agent] = {'status': 'preserved', 'count': len(load_cases(agent))}
        except (ValueError, KeyError, TypeError, OSError) as exc:
            results[agent] = {'status': 'invalid_golden_set', 'error_type': type(exc).__name__,
                              'message': str(exc)}
    return results
