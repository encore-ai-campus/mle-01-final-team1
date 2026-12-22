"""Regression checks for configuration, stage guards and recovery; no real API/GPU calls."""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
from engine.primary_data import read_json,write_json,compact
from engine.workflow import Workflow,validate_config
from engine.runtime_config import resolve_config,save_config
from engine.run_recovery import resume_checkpoint,load_journal
from engine.openai_baseline import run_openai_eval
from engine.local_model import evaluate_local
from engine.reports import stage_report
from engine.notebook_runtime import open_workflow,action
from importlib import import_module
prepare_run=import_module('00_environment.prepare_run')
configure=prepare_run.configure
ROOT=Path(__file__).resolve().parents[1]


class StabilityTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'tuning'/'supervisor_tuning';self.root.mkdir(parents=True)
        shutil.copytree(ROOT/'data',self.root/'data');shutil.copytree(ROOT/'configs',self.root/'configs')
        shutil.copy2(self.root/'configs/smoke.example.json',self.root/'configs/run.json')
        shutil.copy2(ROOT.parent/'.env.example',self.root.parent/'.env.example')
        self.env=self.root.parent/'.env'
        p=patch.dict(os.environ,{'OPENAI_MODEL':'','OPENAI_API_KEY':''});p.start();self.addCleanup(p.stop)
    def cfg(self,**kwargs):
        cfg=read_json(self.root/'configs/run.json');cfg.update(kwargs);write_json(self.root/'configs/run.json',cfg);return cfg
    def configured(self):
        self.cfg(openai_model='mock-model',license_reviewed=['gemma4']);return Workflow(self.root)
    def test_env_fallback_and_explicit_priority(self):
        self.env.write_text('OPENAI_MODEL=env-model\nOPENAI_API_KEY=secret-test-value\n')
        w=Workflow(self.root);self.assertEqual(w.cfg['openai_model'],'env-model')
        self.assertNotIn('secret-test-value',(w.out/'experiment.json').read_text())
        self.assertEqual(resolve_config(self.root,{**w.cfg,'openai_model':'explicit'})['openai_model'],'explicit')
        self.assertEqual(read_json(self.root/'configs/run.json')['openai_model'],'')
    def test_missing_model_preview_and_action_guard(self):
        with contextlib.redirect_stdout(io.StringIO()):
            w=open_workflow(self.root);self.assertIsNotNone(w);self.assertFalse((w.out/'experiment.json').exists())
            self.assertIsNone(action(w,'GPU',False,lambda:self.fail('disabled action must not run'),active=True))
            p=stage_report(w,'01_model_benchmark');self.assertIn('OPENAI_MODEL is empty',p.read_text())
            with self.assertRaises(ValueError):w.start()
        self.assertFalse((w.out/'experiment.json').exists())
    def test_invalid_configuration_errors(self):
        w=Workflow(self.root,freeze=False)
        for changes in ({'learning_rate':float('nan')},{'batch_size':True},{'final_epochs':0},{'dev_limit':'12'},{'openai_model':'invalid model'},{'license_reviewed':'gemma4'}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):validate_config({**w.cfg,**changes},w.models,w.methods)
        self.cfg(openai_model='')
        (self.root/'configs/run.json').write_text('[]')
        with self.assertRaises(ValueError):Workflow(self.root,freeze=False)
    def test_stale_configuration_and_run_preserved(self):
        w=self.configured();path=w.out/'experiment.json';before=path.read_bytes()
        with self.assertRaises(ValueError):save_config(self.root,{**w.cfg,'learning_rate':0.002})
        self.cfg(learning_rate=0.002)
        with self.assertRaises(ValueError):w.start()
        with self.assertRaises(ValueError):Workflow(self.root,freeze=False)
        self.assertEqual(path.read_bytes(),before)
    def test_orphaned_result_protected(self):
        w=Workflow(self.root,freeze=False);write_json(w.out/'base/qwen4/dev_result.json',{'marker':'keep'})
        with self.assertRaises(ValueError):Workflow(self.root,freeze=False)
        self.assertEqual(read_json(w.out/'base/qwen4/dev_result.json'),{'marker':'keep'})
    def test_concurrent_run_lock(self):
        w=self.configured();other=Workflow(self.root,freeze=False)
        with w.execution():
            with self.assertRaisesRegex(RuntimeError,'Another active stage'):other.start()
            w.start()  # same instance can call nested stages
        other.start()
    def test_inactive_model_requires_no_license_prompt(self):
        self.env.write_text('OPENAI_API_KEY=keep-me\nOPENAI_MODEL=env-model\n')
        args=SimpleNamespace(profile=None,run_name=None,model=None)
        with patch('builtins.input',side_effect=AssertionError('unexpected prompt')),contextlib.redirect_stdout(io.StringIO()):
            configure(self.root,args)
        self.assertEqual(read_json(self.root/'configs/run.json')['license_reviewed'],[])

    def test_configure_preserves_key_and_existing_fields(self):
        write_json(self.root/'configs/active_models.json',['qwen4','qwen8','gemma4'])
        self.env.write_text('OPENAI_API_KEY=keep-me\nOPENAI_MODEL=env-model\nOTHER=keep-too\n')
        args=SimpleNamespace(profile=None,run_name=None,model=None)
        with patch('builtins.input',return_value='y'),patch.object(prepare_run,'getpass',side_effect=AssertionError('should not ask for saved key')),contextlib.redirect_stdout(io.StringIO()):
            configure(self.root,args)
        self.assertIn('OTHER=keep-too',self.env.read_text());self.assertIn('keep-me',self.env.read_text())
        cfg=read_json(self.root/'configs/run.json');self.assertEqual(cfg['openai_model'],'env-model');self.assertEqual(cfg['license_reviewed'],['gemma4'])
    def test_checkpoint_incomplete_and_complete(self):
        ck=self.root/'checkpoints';good=ck/'checkpoint-2';good.mkdir(parents=True)
        for name in ('trainer_state.json','optimizer.pt','scheduler.pt','rng_state.pth','adapter_config.json','adapter_model.safetensors'):(good/name).write_text('mock')
        self.assertEqual(resume_checkpoint(ck,True),str(good))
        with self.assertRaises(RuntimeError):resume_checkpoint(ck,False)
        bad=ck/'checkpoint-3';bad.mkdir();(bad/'trainer_state.json').write_text('partial')
        with self.assertRaisesRegex(RuntimeError,'incomplete'):resume_checkpoint(ck,True)
        self.assertTrue(good.exists() and bad.exists())
    def test_api_alias_conflict_does_not_repeat_paid_calls(self):
        w=self.configured();out=w.out/'api-mock';rows=w.dev[:2]
        response={'raw':'{}','predicted':None,'error':'INVALID_JSON','json_valid':True,'latency_ms':1,'generated_tokens':1,'usage':{'output_tokens':1},'resolved_model':'new-model','response_status':'completed'}
        with patch('engine.openai_baseline.predict_openai',return_value=response) as call:
            for _ in range(2):
                with self.assertRaises(RuntimeError):run_openai_eval(rows,w.cat,w.production_prompt,out,'test',model='mock',api_key='not-real',expected_resolved_model='old-model')
            self.assertEqual(call.call_count,1)
        self.assertEqual(read_json(out/'test_journal.json')['records'],[])
        self.assertTrue((out/'test_revision_conflict.json').exists())
    def test_local_evaluation_resumes_completed_rows(self):
        w=self.configured();out=w.out/'local-mock';rows=w.dev[:3]
        fmt=Mock();fmt.prefix.return_value=[1,2,3]
        cuda=Mock();cuda.max_memory_allocated.return_value=0;cuda.max_memory_reserved.return_value=0
        torch=SimpleNamespace(cuda=cuda)
        answers=[(compact(r['output']),2) for r in rows]
        args=(w.model_map['qwen4'],'fixed','bf16',None,rows,w.cat,w.baseline_prompt,w.cfg,out,'dev')
        with patch('engine.local_model.gpu',return_value=torch),patch('engine.local_model.environment',return_value={'mock':True}),patch('engine.local_model.release_gpu'),patch('engine.local_model.load_model',return_value=(object(),fmt)):
            with patch('engine.local_model.generate_raw',side_effect=[answers[0],answers[0],RuntimeError('interrupted')]):
                with self.assertRaises(RuntimeError):evaluate_local(*args)
            journal=read_json(out/'dev_journal.json');self.assertEqual([r['id'] for r in journal['records']],[rows[0]['id']])
            with patch('engine.local_model.generate_raw',side_effect=[answers[1],answers[1],answers[2]]) as call:
                result=evaluate_local(*args);self.assertEqual(call.call_count,3)
            self.assertEqual(result['metrics']['exact_match'],1);self.assertEqual(len(result['records']),3)
            self.assertFalse((out/'dev_journal.json').exists())
    def test_notebook_preview_with_switches_disabled(self):
        previous=Path.cwd()
        # Test both blank model settings and stage prerequisites without live requests.
        from unittest.mock import MagicMock
        with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()),patch('IPython.display.display'),patch.dict(sys.modules,{'torch':SimpleNamespace(__version__='mock',version=SimpleNamespace(cuda=None),cuda=SimpleNamespace(is_available=lambda:False))}):
            try:
                os.chdir(self.root)
                for name in ('api','base','preflight','pilot_train','final_train','final_test'):
                    q=patch.object(Workflow,name,side_effect=AssertionError('Preview must not run '+name));q.start();self.addCleanup(q.stop)
                for path in sorted(ROOT.glob('[0-9][0-9]_*/*.ipynb')):
                    nb=json.loads(path.read_text());ns={}
                    # Notebook kernel cwd is the numbered folder; project root remains shared.
                    (self.root/'engine').mkdir(exist_ok=True)
                    (self.root/'engine/workflow.py').touch()
                    (self.root/path.parent.name).mkdir(exist_ok=True)
                    os.chdir(self.root/path.parent.name)
                    for cell in nb['cells']:
                        if cell['cell_type'] != 'code':
                            continue
                        code = ''.join(cell['source'])
                        flags = r'(?m)^(\s*[A-Z_]+\s*=\s*)(True|False)\b'
                        self.assertNotIn('False', [m[1] for m in re.findall(flags, code)], path.name)
                        code = re.sub(flags, r'\g<1>False', code)
                        exec(compile(code, path.name, 'exec'), ns)
                    run = 'full_selection_v2_01' if path.stem[:2] in ('07','08','09') else 'smoke_v2_01'
                    self.assertTrue((self.root/'runs'/run/'reports'/f'{path.stem}.md').is_file(),path.name)
            finally:os.chdir(previous)
        self.assertFalse((self.root/'runs/smoke_v2_01/experiment.json').exists())

if __name__=='__main__':unittest.main()
