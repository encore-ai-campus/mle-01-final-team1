# Data schema (v2)

`train.json`, `dev.json`, and `test.json` are the unchanged core files. `composition_*.json` adds 41/17/21 same-partition examples. The program passes only the question and conversation input to the learned model; the output is supervised separately. The catalog is attached only for the catalog-aware baselines, never to learned training/inference. IDs, group labels, and expected answers are not injected into user input.

```json
{
  "id": "example-only",
  "group_id": "family:example",
  "kind": "strategy",
  "input": {
    "question": "현재 적금을 유지할지 중도해지해서 다른 적금으로 바꿀지 비교해줘.",
    "recent": []
  },
  "output": {
    "route": "template",
    "selections": [{"template_id": "contract_switch"}]
  }
}
```

`recent` and optional `active_consultation` preserve actual conversation state. No branch fields, extraction fields, or financial advice are gold outputs.

`official_primary_source.json` is the immutable primary-only question/oracle projection from main `dea179fb8f06a20c9828c8aaa8d81c42370431b1`. It is protected by the original question fingerprints, source blob hashes and a projection fingerprint. It is not a train/dev source. The official test accepts explicitly allowed alternatives and projects branch suffixes only after the final model is frozen. Source gold statuses are review_required. The original official oracles are not relabeled. `composition_manifest.json` records source row IDs within the same partition; extensions are synthetic diagnostics. Regenerate the extension with `python dataset_tools/build_composition_extension.py` (supervisor_tuning root) if the core files intentionally change.
