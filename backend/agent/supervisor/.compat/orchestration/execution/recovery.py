"""Compatibility import for the independent prototype.

Canonical implementation: testing/standalone/recovery.py. Not a production stage.
"""
from agent.supervisor.testing.standalone.recovery import (
    Action,
    classify,
    normalize_codes,
    IDENTITY,
    CATALOG_SOURCES,
    USER_SOURCES,
    TRANSIENT_CODES,
    BIND_CODES,
    TERMINAL_CODES,
)

__all__ = ['Action', 'classify', 'normalize_codes', 'IDENTITY', 'CATALOG_SOURCES', 'USER_SOURCES', 'TRANSIENT_CODES', 'BIND_CODES', 'TERMINAL_CODES']
