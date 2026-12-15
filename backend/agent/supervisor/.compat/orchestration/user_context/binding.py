"""Compatibility import for the independent prototype.

Canonical implementation: testing/standalone/binding.py. Not a production stage.
"""
from agent.supervisor.testing.standalone.binding import (
    build_binding,
    project_binding,
)

__all__ = ['build_binding', 'project_binding']
