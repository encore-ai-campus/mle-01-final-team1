"""Legacy package; canonical implementation: agent.supervisor.planning.tasks.recipes."""
from importlib import import_module as _import_module

_target = _import_module('agent.supervisor.planning.tasks.recipes')
if hasattr(_target, "__all__"):
    __all__ = _target.__all__

def __getattr__(name):
    return getattr(_target, name)

def __dir__():
    return sorted(set(globals()) | set(dir(_target)))
