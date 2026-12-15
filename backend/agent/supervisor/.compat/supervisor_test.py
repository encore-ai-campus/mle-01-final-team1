"""Legacy evaluation CLI/import; implementation: testing/cli.py."""
from importlib import import_module as _import_module
import sys as _sys

if __name__ == "__main__":
    from agent.supervisor.testing.cli import main
    raise SystemExit(main())
else:
    _sys.modules[__name__] = _import_module("agent.supervisor.testing.cli")
