"""CPU-only orchestration contract tests (no real GPU or API calls)."""
from contextlib import nullcontext, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from engine.overfit_diagnostic import run_overfit


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")


def hash_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def hash_value(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def adapter_digest(path):
    return hash_file(Path(path) / "adapter_model.safetensors")


class OverfitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        out = root / "runs" / "smoke"
        self.cfg = {"run_name": "smoke", "smoke": True, "license_reviewed": [],
                    "seed": 42, "max_length": 8192, "max_new_tokens": 192,
                    "batch_size": 1, "grad_accum": 8, "learning_rate": 0.0001,
                    "lora_dropout": 0.05, "pilot_epochs": 1, "pilot_max_steps": 2}
        rows = [{"id": f"train_{i}", "input": {"question": str(i)},
                 "output": {"route": "template", "selections": [{"template_id": "foo"}]}}
                for i in range(4)]
        self.spec = {"key": "qwen8", "license_review": False}
        self.method = {"key": "lora32", "quantization": "bf16", "rank": 32, "alpha": 64}
        experiment = {"pilot_ids": [r["id"] for r in rows], "code_sha256": {"workflow.py": "frozen"}}
        self.choice = {"model_key": "qwen8", "method_key": "lora32", "model_revision": "pinned",
                       "smoke": True, "inference_protocol": "learned_no_catalog_v2"}
        self.w = SimpleNamespace(root=root, out=out, cfg=self.cfg, pilot=rows,
                                 splits={"train": rows, "dev": [{"id": "dev"}], "test": [{"id": "test"}]},
                                 cat={"test_catalog": True}, prompt="learned", experiment=experiment,
                                 model_map={"qwen8": self.spec}, method_map={"lora32": self.method},
                                 execution=nullcontext, check_compatible=Mock())
        write_json(out / "experiment.json", experiment)
        write_json(out / "final_choice.json", self.choice)
        write_json(out / "model_revisions.json", {"qwen8": "pinned"})
        write_json(out / "reports" / "02_training_experiment.json", {"untouched": True})
        write_json(out / "pilots" / "qwen8" / "lora32" / "training_result.json", {"untouched": True})
        self.before_score, self.after_score = 0.0, 1.0
        self.steps_override = None
        self.eval = Mock(side_effect=self.evaluate)
        self.train = Mock(side_effect=self.train_adapter)
        self.resolve = Mock(return_value=dict(self.cfg))
        self.fingerprints = Mock(return_value=experiment["code_sha256"])
        self.modules = {
            "engine.local_model": SimpleNamespace(evaluate_local=self.eval, train_adapter=self.train),
            "engine.primary_data": SimpleNamespace(read_json=read_json, write_json=write_json,
                hash_file=hash_file, hash_value=hash_value, adapter_digest=adapter_digest),
            "engine.runtime_config": SimpleNamespace(resolve_config=self.resolve),
            "engine.workflow": SimpleNamespace(code_fingerprints=self.fingerprints),
        }
        guard = patch.dict(sys.modules, self.modules)
        guard.start()
        self.addCleanup(guard.stop)

    def evaluate(self, spec, revision, quantization, adapter, rows, cat, prompt, cfg, out, tag, *, include_catalog):
        self.assertFalse(include_catalog)
        score = self.before_score if tag == "before" else self.after_score
        signature = {"rows_hash": hash_value(rows), "catalog_hash": hash_value(cat),
                     "prompt_hash": hash_value(prompt), "model": spec, "revision": revision,
                     "quantization": quantization, "adapter_hash": adapter_digest(adapter) if adapter else None,
                     "include_catalog": include_catalog, "decoding": "greedy",
                     "max_length": cfg["max_length"], "max_new_tokens": cfg["max_new_tokens"]}
        result = {"signature": signature, "records": [{"id": r["id"]} for r in rows],
                  "metrics": {"n": len(rows), "exact_match": score, "template_micro_f1": score,
                              "template_macro_f1_supported": score, "valid_rate": score,
                              "json_valid_rate": 1.0, "active_context_exact": None}}
        write_json(out / f"{tag}_result.json", result)
        return result

    def train_adapter(self, spec, revision, method, rows, eval_rows, cat, prompt, cfg, out, *, final, resume):
        self.assertIs(rows, eval_rows)
        self.assertFalse(final)
        steps = cfg["pilot_max_steps"] if self.steps_override is None else self.steps_override
        write_json(out / "loss_history.json", [{"step": 1, "loss": 2.0}, {"step": steps, "loss": 0.1}])
        write_json(out / "adapter" / "adapter_config.json", {})
        (out / "adapter" / "adapter_model.safetensors").write_bytes(b"mock weights")
        result = {"signature": {"train_hash": hash_value(rows), "dev_hash": hash_value(rows),
                                "catalog_hash": hash_value(cat), "prompt_hash": hash_value(prompt),
                                "model": spec, "revision": revision, "method": method,
                                "include_catalog": False, "final": final,
                                "max_steps": cfg["pilot_max_steps"], "epochs": cfg["pilot_epochs"],
                                "config": {k: cfg[k] for k in ("seed", "max_length", "max_new_tokens",
                                    "batch_size", "grad_accum", "learning_rate", "lora_dropout")}},
                  "train_n": len(rows), "dev_n": len(rows), "trainable_parameters": 123}
        write_json(out / "training_result.json", result)
        return result

    def run_it(self, **kwargs):
        with redirect_stdout(io.StringIO()):
            return run_overfit(self.w, **kwargs)

    def parent_files(self):
        return {str(p.relative_to(self.w.out)): p.read_bytes() for p in self.w.out.rglob("*")
                if p.is_file() and "diagnostics" not in p.relative_to(self.w.out).parts}

    def test_isolation_and_matched_comparison(self):
        original = self.parent_files()
        result = self.run_it()
        self.assertEqual(original, self.parent_files())
        self.assertEqual(self.cfg["pilot_max_steps"], 2)
        self.assertEqual(self.cfg["grad_accum"], 8)
        self.assertEqual(self.train.call_args.args[7]["pilot_max_steps"], 100)
        self.assertEqual(self.train.call_args.args[7]["grad_accum"], 4)
        self.assertEqual(self.eval.call_count, 2)
        self.assertIsNone(self.eval.call_args_list[0].args[3])
        self.assertEqual(self.eval.call_args_list[1].args[3], Path(result["out"]) / "adapter")
        self.assertEqual(result["summary"]["diagnosis"]["status"], "diagnostic_pass")
        self.assertFalse(result["summary"]["eligible_for_final_selection"])
        self.assertTrue((Path(result["out"]) / "comparison.csv").is_file())
        self.assertTrue((Path(result["out"]) / "summary.json").is_file())
        self.assertIsNone(next(x for x in result["summary"]["comparison"] if x["metric"] == "active_context_exact")["change"])

    def test_resume_requires_explicit_flag_and_same_manifest(self):
        self.run_it()
        with self.assertRaisesRegex(ValueError, "resume=True"):
            self.run_it()
        with self.assertRaisesRegex(ValueError, "config changed"):
            self.run_it(resume=True, max_steps=200)
        self.run_it(resume=True)
        self.assertTrue(self.train.call_args.kwargs["resume"])
        self.run_it(diagnostic_name="overfit_v2", max_steps=200)

    def test_rejects_invalid_name_before_gpu(self):
        with self.assertRaises(ValueError):
            self.run_it(diagnostic_name="../final")
        self.eval.assert_not_called()
        self.train.assert_not_called()

    def test_rejects_changed_parent_configuration(self):
        self.resolve.return_value = {**self.cfg, "pilot_max_steps": 100}
        with self.assertRaisesRegex(ValueError, "Run config changed"):
            self.run_it()
        self.eval.assert_not_called()

    def test_rejects_changed_engine(self):
        self.fingerprints.return_value = {"workflow.py": "changed"}
        with self.assertRaisesRegex(ValueError, "engine code changed"):
            self.run_it()
        self.eval.assert_not_called()

    def test_rejects_nontrain_rows(self):
        self.w.splits["train"] = self.w.splits["dev"]
        with self.assertRaisesRegex(ValueError, "original train split"):
            self.run_it()
        self.eval.assert_not_called()

    def test_rejects_incorrect_revision(self):
        write_json(self.w.out / "model_revisions.json", {"qwen8": "changed"})
        with self.assertRaisesRegex(ValueError, "revision differs"):
            self.run_it()
        self.train.assert_not_called()

    def test_incomplete_steps_do_not_pass(self):
        self.steps_override = 2
        result = self.run_it()["summary"]
        self.assertEqual(result["diagnosis"]["status"], "inconclusive_training_evidence")

    def test_no_improvement_is_not_success(self):
        self.after_score = 0.0
        result = self.run_it()["summary"]
        self.assertEqual(result["diagnosis"]["status"], "investigate_no_measured_improvement")

    def test_partial_learning(self):
        self.after_score = 0.5
        result = self.run_it()["summary"]
        self.assertEqual(result["diagnosis"]["status"], "learning_observed_review_needed")

    def test_bad_eval_signature_rejected_before_training(self):
        original = self.evaluate
        def bad(*args, **kwargs):
            r = original(*args, **kwargs)
            r["signature"]["include_catalog"] = True
            return r
        self.eval.side_effect = bad
        with self.assertRaisesRegex(ValueError, "evaluation signature mismatch"):
            self.run_it()
        self.train.assert_not_called()

    def test_failure_preserves_parent_and_no_summary(self):
        original = self.parent_files()
        self.train.side_effect = RuntimeError("mock GPU failure")
        with self.assertRaisesRegex(RuntimeError, "mock GPU failure"):
            self.run_it()
        self.assertEqual(original, self.parent_files())
        self.assertFalse((self.w.out / "diagnostics" / "overfit_v1" / "summary.json").exists())


if __name__ == "__main__":
    unittest.main()
