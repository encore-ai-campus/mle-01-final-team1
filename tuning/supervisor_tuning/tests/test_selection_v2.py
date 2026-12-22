"""Offline integration test with synthetic adapter files and predictions."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from engine.hf_upload import preview
from engine.primary_data import (hash_value, adapter_digest, record_fields, write_json,
                                 read_json, evaluate_records)
from engine.workflow import ROOT
from selection_v2.workflow import SelectionV2


def train(spec, revision, method, rows, dev, cat, prompt, cfg, out, **options):
    adapter = out / 'adapter'
    write_json(adapter / 'adapter_config.json', dict(peft_type='LORA', base_model_name_or_path=spec['id']))
    (adapter / 'adapter_model.safetensors').write_bytes(b'v2')
    result = dict(signature=dict(final=options['final'], include_catalog=False,
                                 train_hash=hash_value(rows), model=spec, method=method,
                                 revision=revision, prompt_hash=hash_value(prompt)),
                  train_seconds=1, peak_allocated_gib=1, peak_reserved_gib=1)
    write_json(out / 'training_result.json', result)
    return result


def evaluate(spec, revision, quantization, adapter, rows, cat, prompt, cfg, out, tag, **options):
    sig = dict(model=spec, revision=revision, quantization=quantization,
               adapter_hash=adapter_digest(adapter), rows_hash=hash_value(rows),
               catalog_hash=hash_value(cat), prompt_hash=hash_value(prompt),
               max_length=cfg['max_length'], max_new_tokens=cfg['max_new_tokens'],
               decoding='greedy', **options)
    records = [dict(record_fields(r), predicted=r['output']) for r in rows]
    result = dict(signature=sig, metrics=evaluate_records(records, cat), meta={}, records=records)
    write_json(out / (tag+'_result.json'), result)
    return result


class ExtensionTests(TestCase):
    @patch.dict('sys.modules', {'pandas': Mock()})
    def test_enabled_notebook_actions(self):
        with TemporaryDirectory() as tmp:
            w = Mock(out=Path(tmp))
            write_json(w.out/'comparison/summary.json', [])
            w.final_table.return_value = []
            upload = Mock(return_value='mock-commit')
            ns = dict(w=w, upload=upload, preview=Mock(), write_json=write_json,
                      print=Mock(), display=Mock())
            for stage in ('06', '07', '08', '09'):
                path = next(ROOT.glob(stage + '_*/*.ipynb'))
                cells = read_json(path)['cells']
                code = next(''.join(c['source']) for c in cells if c['cell_type']=='code'
                            and any(line.startswith(('RUN_TRAIN =', 'RUN_TEST =', 'UPLOAD ='))
                                    for line in c['source']))
                exec(compile(code, path.name, 'exec'), ns)
            w.final_train.assert_called_once_with(resume=True)
            w.compare.assert_called_once_with()
            self.assertEqual([call.args[1] for call in upload.call_args_list],
                             ['supervisor-qwen3-8b-lora-v1', 'supervisor-qwen3-8b-lora-selection-v2'])

    def test_separate_training_paired_evaluation_upload_gate(self):
        w = SelectionV2(ROOT)
        self.assertEqual([len(w.splits[k]) for k in ('train','dev','test')], [4599,740,636])
        self.assertEqual([len(w.original),len(w.challenge)], [298,338])
        with TemporaryDirectory() as tmp:
            w.source = Path(tmp)/'v1'
            w.out = Path(tmp)/'v2'
            adapter = w.source/'final/adapter'
            write_json(adapter/'adapter_config.json', {})
            (adapter/'adapter_model.safetensors').write_bytes(b'v1')
            digest = adapter_digest(adapter)
            choice = dict(model_key='qwen8', method_key='lora32', model_revision='fixed')
            with patch.object(w, 'baseline', return_value=(choice,digest)), \
                 patch('engine.local_model.train_adapter', side_effect=train), \
                 patch('engine.local_model.evaluate_local', side_effect=evaluate):
                w.start()
                orphan = w.out/'final/checkpoints/checkpoint-50'
                orphan.mkdir(parents=True)
                with self.assertRaisesRegex(ValueError, 'training configuration'):
                    w.final_train(resume=True)
                orphan.rmdir()
                w.final_train(resume=True)
                with self.assertRaises(FileNotFoundError):
                    preview(w)
                scores = w.compare()
                self.assertEqual({r['group'] for r in scores}, {'original','challenge','official'})
                self.assertEqual(preview(w)['base'], 'Qwen/Qwen3-8B')
                self.assertEqual(adapter_digest(adapter), digest)
                path = w.out/'comparison/v2_official_result.json'
                changed = read_json(path)
                changed['signature']['adapter_hash'] = digest
                write_json(path, changed)
                with self.assertRaises(ValueError):
                    preview(w)
