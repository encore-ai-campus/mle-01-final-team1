"""Run pure tests in a folder-only distribution, not an integration test.

Skip package initializers that eagerly import the unavailable parent backend.
Do not use this loader as the production import path or in place of full pytest.
All tested module bodies are real files; the staged Decision tests use fake HTTP.
"""
import importlib
from pathlib import Path
import sys
import types
import unittest


def main():
    root = Path(__file__).resolve().parents[2]
    if root.name != 'supervisor' or root.parent.name != 'agent':
        raise SystemExit('Place the folder under agent/supervisor first.')
    sys.path.insert(0, str(root.parent.parent))
    for name, relative in (
        ('agent.supervisor', ''),
        ('agent.supervisor.services', 'services'),
        ('agent.supervisor.services.llm', 'services/llm'),
        ('agent.supervisor.engine.execution', 'engine/execution'),
    ):
        pkg = types.ModuleType(name)
        pkg.__path__ = [str(root / relative)] + ([str(root / '.compat')] if not relative else [])
        sys.modules[name] = pkg
        parent, attr = name.rsplit('.', 1)
        setattr(importlib.import_module(parent), attr, pkg)
    suite = unittest.TestSuite()
    loader = unittest.TestLoader()
    for module in ('test_locked_adaptive', 'test_profile_prepare_contract',
                   'test_staged_decision', 'test_coverage_runtime', 'test_scoped_jobs', 'test_historical_reference'):
        suite.addTests(loader.loadTestsFromName('agent.supervisor.testing.regression.' + module))
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
