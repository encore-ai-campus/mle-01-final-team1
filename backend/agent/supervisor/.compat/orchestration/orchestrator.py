"""Compatibility import for the independent prototype.

Canonical implementation: testing/standalone/orchestrator.py. Not a production stage.
"""
from agent.supervisor.testing.standalone.orchestrator import (
    Supervisor,
)

__all__ = ['Supervisor']
