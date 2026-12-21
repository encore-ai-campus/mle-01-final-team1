import tempfile
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from engine.workflow import Workflow, load_api_key, rank_key
from engine.primary_data import read_json, write_json, hash_value
from engine.local_model import ChatFormat, render_messages

ROOT=Path(__file__).resolve().parents[1]

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'tuning'/'supervisor_tuning';self.root.mkdir(parents=True)
        shutil.copytree(ROOT/'data',self.root/'data');shutil.copytree(ROOT/'configs',self.root/'configs')
        shutil.copy2(self.root/'configs/smoke.example.json',self.root/'configs/run.json')
    def configure(self,profile='smoke'):
        cfg=read_json(self.root/'configs'/f'{profile}.example.json')
        cfg.update(openai_model='fake-model',license_reviewed=['gemma4'])
        write_json(self.root/'configs/run.json',cfg)
        return cfg
    def test_env_exact_path(self):
        (self.root.parent.parent/'.env').write_text('OPENAI_API_KEY=wrong\n')
        (self.root.parent/'.env').write_text('OPENAI_API_KEY="test-key"\nUNRELATED=never-load\n')
        self.assertEqual(load_api_key(self.root,{'OPENAI_API_KEY':'fallback'}),'test-key')
        (self.root.parent/'.env').unlink()
        self.assertEqual(load_api_key(self.root,{'OPENAI_API_KEY':'fallback'}),'fallback')
        with self.assertRaises(ValueError):load_api_key(self.root,{})
    def test_shared_hf_cache_and_override(self):
        import os
        with patch.dict(os.environ, {}, clear=True):
            Workflow(self.root, freeze=False)
            self.assertEqual(os.environ['HF_HOME'],str(self.root.parent/'hf_cache'))
        with patch.dict(os.environ, {'HF_HOME':'external-cache'}, clear=True):
            Workflow(self.root, freeze=False)
            self.assertEqual(os.environ['HF_HOME'],'external-cache')
    def test_preview_does_not_freeze(self):
        w=Workflow(self.root,freeze=False);self.assertEqual(w.audit['rows'],3727)
        self.assertFalse(w.out.exists())
    def test_unconfigured_key_model_and_licenses(self):
        with patch.dict('os.environ',{'OPENAI_MODEL':''}):
            with self.assertRaises(ValueError):Workflow(self.root)
        c=self.configure();c['license_reviewed']=[];write_json(self.root/'configs/run.json',c)
        w=Workflow(self.root)
        with self.assertRaises(RuntimeError):w._model_revision('gemma4')
    def test_freeze_and_smoke_guard(self):
        cfg=self.configure();w=Workflow(self.root)
        self.assertTrue((w.out/'experiment.json').exists());self.assertEqual(len(w.dev),12);self.assertEqual(len(w.pilot),32)
        with self.assertRaises(ValueError):w.final_train()
        with self.assertRaises(ValueError):w._final_ready()
        cfg['learning_rate']=0.01;write_json(self.root/'configs/run.json',cfg)
        with self.assertRaises(ValueError):Workflow(self.root)
    def test_rank_and_select_without_test(self):
        self.configure();w=Workflow(self.root)
        def result(rows,score,include_catalog=False):
            return {'metrics':{'exact_match':score,'template_macro_f1_supported':score,'valid_rate':1,'latency_mean_ms':10},
                    'meta':{},'signature':{'rows_hash':hash_value(rows),'catalog_hash':hash_value(w.cat),'prompt_hash':hash_value(w.baseline_prompt if include_catalog else w.prompt),'include_catalog':include_catalog},
                    'records':[{'id':r['id']} for r in rows]}
        for i,k in enumerate(w.model_map):write_json(w.out/'base'/k/'dev_result.json',result(w.dev,i/10,True))
        with patch.object(w,'api_metrics',return_value=({'exact_match':0.9},{})):
            proposal=w.shortlist(confirm=True)
        self.assertEqual(proposal['candidates'],['gemma4','qwen8'])
        for i,k in enumerate(proposal['candidates']):
            p=w.out/'pilots'/k/'lora16';write_json(p/'dev_result.json',result(w.dev,(i+1)/2));write_json(p/'training_result.json',{})
        winner=w.pilot_model(confirm=True);self.assertEqual(winner,'qwen8')
        for k,score in [('lora32',.7),('qlora16',.8)]:
            p=w.out/'pilots'/winner/k;write_json(p/'dev_result.json',result(w.dev,score));write_json(p/'training_result.json',{})
        with patch.object(w,'_model_revision',return_value='mock-sha'):
            self.assertEqual(w.freeze_final(confirm=True)['method_key'],'lora16')
        self.assertFalse((w.out/'final/test_result.json').exists())
    def test_full_guard(self):
        self.configure('full');w=Workflow(self.root)
        self.assertEqual(len(w.dev),398);self.assertEqual(len(w.pilot),600)
        with self.assertRaises(FileNotFoundError):w._final_ready()
    def test_model_roster_and_reasoning(self):
        from engine.workflow import validate_config
        cfg=self.configure();w=Workflow(self.root,freeze=False)
        self.assertEqual(set(w.model_map),{'qwen4','qwen8','gemma4'})
        self.assertEqual(w.cfg['openai_reasoning_effort'],None)
        for effort in (None,'none','minimal','low','medium','high','xhigh'):
            validate_config({**cfg,'openai_reasoning_effort':effort},w.models,w.methods)
        with self.assertRaises(ValueError):
            validate_config({**cfg,'openai_reasoning_effort':'unsupported'},w.models,w.methods)
    def test_rank_tie(self):
        a={'exact_match':.8,'template_macro_f1_supported':.7,'valid_rate':1,'latency_mean_ms':10}
        self.assertGreater(rank_key(a),rank_key({**a,'latency_mean_ms':20}))
    def test_chat_template_and_completion_mask(self):
        class Fake:
            pad_token_id=1;eos_token_id=2
            def apply_chat_template(self,msgs,**kwargs):
                self.msgs=msgs;self.kwargs=kwargs;return 'prefix'
            def encode(self,text,**kwargs):return [4,5,6] if text=='prefix' else [7,8]
            def convert_tokens_to_ids(self,text):return 106
        self.configure();w=Workflow(self.root)
        f=Fake();spec=w.model_map['qwen8'];chat=ChatFormat(f,f,spec,[2]);r=chat.training_row(w.pilot[0],w.cat,w.prompt,20,8)
        self.assertEqual(r['labels'],[-100,-100,-100,7,8,2]);self.assertFalse(f.kwargs['enable_thinking'])
        with self.assertRaises(ValueError):chat.training_row(w.pilot[0],w.cat,w.prompt,5,8)
        f=Fake();gem=ChatFormat(f,f,w.model_map['gemma4'],[2,106]);r=gem.training_row(w.pilot[0],w.cat,w.prompt,20,8)
        self.assertEqual(r['labels'][-1],106);self.assertEqual(f.msgs[0]['content'][0]['type'],'text')

if __name__=='__main__':unittest.main()
