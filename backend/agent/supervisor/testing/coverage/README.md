# Coverage design reference

The immutable v3 design snapshot is in `design_v3/`. These manifests and CSVs
are proposed coverage targets and review fixtures, not a runtime registry or
new production golden-set results. The actual authoritative implementation is
`planning/tasks/registry.py`, `planning/tasks/compiler.py`,
`planning/scenarios/registry.py`, `planning/scenarios/composition.py`, and the
execution gates. Unsupported target modes remain blocked. Do not duplicate
these JSON manifests into prompts as a second runtime source of truth.
