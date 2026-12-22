"""Isolated train-set memorization diagnostic for learned_no_catalog_v2.

Reuse the existing training and evaluation engine without changing the frozen
experiment, selection results, production adapter or held-out dataset.
"""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path

PROTOCOL = "learned_no_catalog_v2"
DIAGNOSTIC_VERSION = 1
METRICS = (
    "exact_match", "route_accuracy", "template_exact", "template_micro_f1",
    "template_macro_f1_supported", "valid_rate", "json_valid_rate",
    "multi_template_exact", "strategy_positive_exact", "active_context_exact",
    "missed_ids", "extra_ids",
)
TARGETS = {
    "exact_match": 0.90,
    "template_micro_f1": 0.95,
    "template_macro_f1_supported": 0.90,
    "valid_rate": 1.0,
    "json_valid_rate": 1.0,
}


def _positive_int(name, value):
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _validate_options(name, max_steps, batch_size, grad_accum, resume):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("diagnostic_name must contain only letters, digits, _ or -")
    for key, value in (("max_steps", max_steps), ("batch_size", batch_size),
                       ("grad_accum", grad_accum)):
        _positive_int(key, value)
    if type(resume) is not bool:
        raise ValueError("resume must be boolean")


def _check_eval(result, rows, spec, revision, method, cat, prompt, adapter_hash, cfg):
    from .primary_data import hash_value

    signature = result["signature"]
    expected = {
        "rows_hash": hash_value(rows), "catalog_hash": hash_value(cat),
        "prompt_hash": hash_value(prompt), "model": spec, "revision": revision,
        "quantization": method["quantization"], "adapter_hash": adapter_hash,
        "include_catalog": False, "decoding": "greedy",
        "max_length": cfg["max_length"], "max_new_tokens": cfg["max_new_tokens"],
    }
    if any(signature.get(k) != v for k, v in expected.items()):
        raise ValueError("Overfit evaluation signature mismatch")
    if [r["id"] for r in result["records"]] != [r["id"] for r in rows]:
        raise ValueError("Overfit evaluation row order mismatch")
    if result["metrics"]["n"] != len(rows):
        raise ValueError("Overfit evaluation row count mismatch")


def _check_training(result, rows, spec, revision, method, cat, prompt, cfg):
    from .primary_data import hash_value

    sig = result["signature"]
    expected = {
        "train_hash": hash_value(rows), "dev_hash": hash_value(rows),
        "catalog_hash": hash_value(cat), "prompt_hash": hash_value(prompt),
        "model": spec, "revision": revision, "method": method,
        "include_catalog": False, "final": False,
        "max_steps": cfg["pilot_max_steps"], "epochs": cfg["pilot_epochs"],
        "config": {k: cfg[k] for k in ("seed", "max_length", "max_new_tokens",
                   "batch_size", "grad_accum", "learning_rate", "lora_dropout")},
    }
    if any(sig.get(k) != v for k, v in expected.items()):
        raise ValueError("Overfit training signature mismatch")
    if result["train_n"] != len(rows) or result["dev_n"] != len(rows):
        raise ValueError("Overfit training row count mismatch")


def _finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _loss_summary(history):
    steps = [entry["step"] for entry in history
             if type(entry.get("step")) is int]
    losses = [entry["loss"] for entry in history
              if _finite_number(entry.get("loss"))]
    eval_losses = [entry["eval_loss"] for entry in history
                   if _finite_number(entry.get("eval_loss"))]
    return {
        "logged_steps": max(steps, default=None),
        "first_logged_train_loss": losses[0] if losses else None,
        "last_logged_train_loss": losses[-1] if losses else None,
        "first_logged_eval_loss": eval_losses[0] if eval_losses else None,
        "last_logged_eval_loss": eval_losses[-1] if eval_losses else None,
        "train_loss_points": len(losses),
        "eval_loss_points": len(eval_losses),
    }


def _comparison(before, after):
    result = []
    for metric in METRICS:
        a, b = before.get(metric), after.get(metric)
        result.append({"metric": metric, "before": a, "after": b,
                       "change": b - a if _finite_number(a) and _finite_number(b) else None})
    return result


def _diagnosis(before, after, loss, training, max_steps):
    checks = {
        name: _finite_number(after.get(name)) and after[name] >= target
        for name, target in TARGETS.items()
    }
    steps = loss["logged_steps"]
    completed = (type(steps) is int and steps >= max_steps and
                 loss["train_loss_points"] > 0 and
                 training.get("trainable_parameters", 0) > 0)
    if not completed:
        status = "inconclusive_training_evidence"
    elif all(checks.values()):
        status = "diagnostic_pass"
    elif any(after.get(k, 0) is not None and before.get(k, 0) is not None
             and after.get(k, 0) > before.get(k, 0)
             for k in ("exact_match", "template_micro_f1", "valid_rate")):
        status = "learning_observed_review_needed"
    else:
        status = "investigate_no_measured_improvement"
    return {"status": status, "targets": dict(TARGETS), "checks": checks,
            "training_evidence_complete": completed,
            "note": "Heuristic train-set diagnostic only; not a model-selection or deployment gate."}


def _write_csv(path, rows):
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("metric", "before", "after", "change"))
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def run_overfit(w, *, diagnostic_name="overfit_v1", max_steps=100,
                batch_size=1, grad_accum=4, resume=False):
    """Train/evaluate the same frozen pilot rows, under an isolated directory.

    A completed smoke stage 02 is required. Reusing an existing diagnostic
    requires resume=True and an identical manifest. A changed configuration
    requires a new diagnostic_name. No OpenAI call or held-out evaluation occurs.
    """
    from .local_model import evaluate_local, train_adapter
    from .primary_data import adapter_digest, hash_file, hash_value, read_json, write_json
    from .runtime_config import resolve_config
    from .workflow import code_fingerprints

    _validate_options(diagnostic_name, max_steps, batch_size, grad_accum, resume)
    if w is None:
        raise ValueError("Open the existing stage 02 workflow first")
    with w.execution():
        w.check_compatible()
        if not w.cfg["smoke"]:
            raise ValueError("Overfit diagnostic requires the completed smoke run")
        if resolve_config(w.root) != w.cfg:
            raise ValueError("Run config changed; reopen the original smoke workflow")
        parent = w.out / "experiment.json"
        if not parent.is_file() or read_json(parent) != w.experiment:
            raise ValueError("Frozen parent experiment required")
        if code_fingerprints() != w.experiment["code_sha256"]:
            raise ValueError("Frozen engine code changed; reopen a compatible workflow")
        choice = read_json(w.out / "final_choice.json")
        if choice.get("smoke") is not True or choice.get("inference_protocol") != PROTOCOL:
            raise ValueError("Confirmed stage 02 smoke choice with no-catalog protocol required")
        key, method_key, revision = choice["model_key"], choice["method_key"], choice["model_revision"]
        spec, method = w.model_map[key], w.method_map[method_key]
        if not isinstance(revision, str) or not revision:
            raise ValueError("Pinned model revision required")
        if read_json(w.out / "model_revisions.json").get(key) != revision:
            raise ValueError("Frozen model revision differs from stage 02 choice")
        if spec.get("license_review") and key not in w.cfg["license_reviewed"]:
            raise ValueError("Model license review required")
        rows = list(w.pilot)
        row_ids = [r["id"] for r in rows]
        if not rows or row_ids != w.experiment["pilot_ids"] or len(set(row_ids)) != len(rows):
            raise ValueError("Frozen pilot rows required")
        train_by_id = {r["id"]: r for r in w.splits["train"]}
        if any(train_by_id.get(r["id"]) != r for r in rows):
            raise ValueError("Pilot rows must come only from the original train split")
        if not any(r["output"]["selections"] for r in rows):
            raise ValueError("Overfit diagnostic requires positive template examples")

        cfg = {**w.cfg, "pilot_max_steps": max_steps, "batch_size": batch_size,
               "grad_accum": grad_accum}
        out = w.out / "diagnostics" / diagnostic_name
        manifest = {
            "diagnostic_version": DIAGNOSTIC_VERSION, "diagnostic_only": True,
            "parent_run": w.cfg["run_name"], "parent_experiment_sha256": hash_file(parent),
            "diagnostic_code_sha256": hash_file(Path(__file__)),
            "protocol": PROTOCOL, "include_catalog": False, "choice": choice,
            "model": spec, "method": method, "revision": revision,
            "rows_hash": hash_value(rows), "row_ids": row_ids,
            "same_train_eval_rows": True, "catalog_hash": hash_value(w.cat),
            "prompt_hash": hash_value(w.prompt),
            "config": {k: cfg[k] for k in ("seed", "max_length", "max_new_tokens",
                       "batch_size", "grad_accum", "learning_rate", "lora_dropout",
                       "pilot_epochs", "pilot_max_steps")},
        }
        manifest_path = out / "diagnostic_manifest.json"
        if manifest_path.is_file():
            if read_json(manifest_path) != manifest:
                raise ValueError("Diagnostic config changed; choose a new diagnostic_name")
            if not resume:
                raise ValueError("Diagnostic exists; set resume=True or choose a new diagnostic_name")
        elif out.exists():
            raise ValueError("Diagnostic directory without manifest; choose a new diagnostic_name")
        else:
            write_json(manifest_path, manifest)

        print(f"Overfit: {key}/{method_key}, {len(rows)} train rows, {max_steps} steps")
        print("[1/3] Evaluate original base (no catalog)")
        before = evaluate_local(spec, revision, method["quantization"], None,
                                rows, w.cat, w.prompt, cfg, out, "before", include_catalog=False)
        _check_eval(before, rows, spec, revision, method, w.cat, w.prompt, None, cfg)
        print("[2/3] Train a fresh diagnostic adapter (same rows for loss evaluation)")
        training = train_adapter(spec, revision, method, rows, rows, w.cat, w.prompt,
                                 cfg, out, final=False, resume=resume)
        _check_training(training, rows, spec, revision, method, w.cat, w.prompt, cfg)
        adapter = out / "adapter"
        digest = adapter_digest(adapter)
        print("[3/3] Reload diagnostic adapter and evaluate the same rows")
        after = evaluate_local(spec, revision, method["quantization"], adapter,
                               rows, w.cat, w.prompt, cfg, out, "after", include_catalog=False)
        _check_eval(after, rows, spec, revision, method, w.cat, w.prompt, digest, cfg)
        history = read_json(out / "loss_history.json")
        loss = _loss_summary(history)
        comparison = _comparison(before["metrics"], after["metrics"])
        summary = {
            "diagnostic_only": True, "same_train_eval_rows": True,
            "eligible_for_final_selection": False, "protocol": PROTOCOL,
            "model": key, "method": method_key, "revision": revision,
            "n": len(rows), "config": manifest["config"], "adapter_sha256": digest,
            "before": before["metrics"], "after": after["metrics"],
            "training": training, "loss": loss, "comparison": comparison,
            "diagnosis": _diagnosis(before["metrics"], after["metrics"], loss, training, max_steps),
        }
        _write_csv(out / "comparison.csv", comparison)
        write_json(out / "summary.json", summary)
        print("Diagnostic saved:", out)
        return {"out": str(out), "summary": summary}
