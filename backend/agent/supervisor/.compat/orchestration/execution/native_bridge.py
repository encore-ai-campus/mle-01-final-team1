"""Compatibility import for the independent prototype.

Canonical implementation: testing/standalone/native_bridge.py. Not a production stage.
"""
from agent.supervisor.testing.standalone.native_bridge import (
    NativeCompiler,
    native_decider,
)

__all__ = ['NativeCompiler', 'native_decider']
