"""Legacy import alias; implementation: agent.supervisor.testing.regression.test_profile_prepare_contract."""
from importlib import import_module as _import_module
import sys as _sys

if __name__ == "__main__":
    from runpy import run_module as _run_module
    _run_module('agent.supervisor.testing.regression.test_profile_prepare_contract', run_name="__main__", alter_sys=True)
else:
    _sys.modules[__name__] = _import_module('agent.supervisor.testing.regression.test_profile_prepare_contract')
