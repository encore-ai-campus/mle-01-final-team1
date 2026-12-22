"""Validate the reorganized user-facing layout and auth/CLI contracts without live calls."""
import contextlib
import importlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from engine.local_model import hub_token
from engine.primary_data import read_json, write_json
from engine.reports import STAGES
from selection_v2.workflow import STAGES as V2_STAGES
from engine.workflow import ROOT, code_fingerprints, Workflow

prepare = importlib.import_module('00_environment.prepare_run')


class LayoutTests(unittest.TestCase):
    def test_stage_paths_and_report_names(self):
        notebooks = sorted(ROOT.glob('[0-9][0-9]_*/*.ipynb'))
        self.assertEqual([p.stem for p in notebooks], STAGES + V2_STAGES)
        self.assertFalse(list(ROOT.glob('*.ipynb')))
        self.assertEqual(len(STAGES + V2_STAGES), 10)
        for p in notebooks:
            self.assertEqual(p.parent.name, p.stem)
            nb = json.loads(p.read_text(encoding='utf-8'))
            cells = [ ''.join(c['source']) for c in nb['cells'] if c['cell_type'] == 'code']
            for i, code in enumerate(cells):
                compile(code, f'{p.name}:{i}', 'exec')
            self.assertIn(f"report(w,'{p.stem}')", cells[-1])
        self.assertFalse(list(ROOT.glob('test_*.py')))
        self.assertTrue((ROOT/'00_environment/prepare_run.py').is_file())
        self.assertTrue(all((ROOT/'engine'/name).is_file() for name in code_fingerprints()))

    def test_public_and_gated_token_policy_in_access_check(self):
        models = read_json(ROOT/'configs/models.json')
        stub = SimpleNamespace(root=ROOT,audit={},cfg={'top_k':2,'run_name':'test','openai_model':'mock','license_reviewed':['gemma4']},models=models,readiness=lambda:[])
        download = Mock(return_value='config.json')
        with patch.object(prepare,'Workflow',return_value=stub), patch.object(prepare,'init_hf_home',return_value='/mock/cache'), patch.dict(sys.modules,{'huggingface_hub':SimpleNamespace(hf_hub_download=download)}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(prepare.main(['--hf-check']),0)
        self.assertEqual([c.kwargs['token'] for c in download.call_args_list],[False,False])
        self.assertEqual(list(stub.model_map), ['qwen4', 'qwen8'])
        self.assertEqual([hub_token(m) for m in models],[False,False,True])

    def test_revision_resolution_uses_same_token_policy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'tuning'/'supervisor_tuning';root.mkdir(parents=True)
            shutil.copytree(ROOT/'data',root/'data');shutil.copytree(ROOT/'configs',root/'configs')
            cfg=read_json(root/'configs/smoke.example.json');cfg.update(openai_model='mock',license_reviewed=['gemma4']);write_json(root/'configs/run.json',cfg)
            w=Workflow(root);mock=Mock(return_value=SimpleNamespace(sha='revision'))
            with patch.dict(sys.modules,{'huggingface_hub':SimpleNamespace(model_info=mock)}):
                for key in w.model_map:self.assertEqual(w._model_revision(key),'revision')
            self.assertEqual([c.kwargs['token'] for c in mock.call_args_list],[False,False,True])

    def test_refresh_key_preserves_other_values(self):
        from dotenv import dotenv_values
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'tuning'/'supervisor_tuning';root.mkdir(parents=True)
            shutil.copytree(ROOT/'configs',root/'configs')
            env=root.parent/'.env';env.write_text('OPENAI_API_KEY=old-key\nOPENAI_MODEL=mock-model\nOTHER=keep\n',encoding='utf-8')
            args=SimpleNamespace(profile=None,run_name=None,model=None,refresh_api_key=True)
            with patch.object(prepare,'getpass',return_value='new-key'),patch('builtins.input',return_value='y'),contextlib.redirect_stdout(io.StringIO()) as captured:
                prepare.configure(root,args)
            self.assertNotIn('new-key',captured.getvalue())
            self.assertEqual(dotenv_values(env)['OPENAI_API_KEY'],'new-key')
            self.assertEqual(dotenv_values(env)['OTHER'],'keep')

    def test_prepare_cli_from_outside_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc=subprocess.run([sys.executable,str(ROOT/'00_environment/prepare_run.py'),'--help'],cwd=tmp,capture_output=True,text=True)
        self.assertEqual(proc.returncode,0,proc.stderr)
        self.assertIn('--refresh-api-key',proc.stdout)
