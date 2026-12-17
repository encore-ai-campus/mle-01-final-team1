# Verification (folder-only environment)

Baseline: supervisor_adaptive_replacement.zip. No repository changes made.

- Parsed 227 Python source files via ast.parse (all passed). compileall also passed.
- 55 actual module tests passed using check_isolated.py: 16 locked adaptive, 15 existing Profile response contracts, 11 staged Decision/fake HTTP, 13 coverage and existing recipe variants. The isolated loader bypasses package initializers only, since parent `agent.contracts`, `agent.consultation`, LangGraph/LangChain are unavailable. This is not evidence of a successfully imported production package or parent Graph run.
- v3 design reference verification: 47 old templates, 16 old scenario definitions, 29 retained acceptance cases, 115 baseline rows and 86 additional review cases; all manifest checks passed. No accuracy measurement.
- Existing public entrypoint, engine/graph.py, engine/state.py, Profile service ports, Profile request/return contract and resolver are byte-identical to baseline. The parent repository is not included and not modified.
- Original 228 source/support files preserved; 21 modified including README; no removals. Added modules, docs, and design snapshot (see archive manifest).
- NOT RUN: full package import, all legacy regression tests, real MainState/Graph/Dispatcher, actual integrated Profile/Fund/Final Advice binding, real HTTP/DB, live evaluation, Ruff (not installed). New scope/cross-branch execution and legacy protected workflows still need full integration verification. Read README_REPLACEMENT.md before replacing.

## Modified baseline files

- `README_REPLACEMENT.md`
- `context/continuity/session.py`
- `context/requirements.py`
- `engine/controller.py`
- `engine/decision/selector.py`
- `engine/execution/locked_runtime.py`
- `engine/execution/native_runtime.py`
- `engine/execution/prepared_runtime.py`
- `engine/execution/scenario_options.py`
- `planning/scenarios/composition.py`
- `planning/scenarios/registry.py`
- `planning/semantic/catalog.py`
- `planning/tasks/catalog_view.py`
- `planning/tasks/compiler.py`
- `planning/tasks/recipes/goals.py`
- `planning/tasks/recipes/savings.py`
- `planning/tasks/registry.py`
- `testing/regression/test_locked_adaptive.py`
- `testing/regression/test_model_settings.py`
- `testing/regression/test_scenario_advice_flow.py`
- `testing/regression/test_scenario_composition.py`
