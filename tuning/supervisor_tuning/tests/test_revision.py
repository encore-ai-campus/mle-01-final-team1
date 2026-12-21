"""No paid calls, CUDA, or fabricated measurement files in the shipped package."""
import io
import json
import tempfile
import unittest
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch
from engine.primary_data import (read_json,write_json,hash_value,ids,messages,coverage,evaluate_records,record_fields,
                          compact,LEARNED_PROMPT,adapter_digest,ROUTES,primary_input,validate_decision)
from engine.workflow import Workflow
from engine.official_eval import load_official
from engine.reports import stage_report,STAGES,export_adapter
ROOT=Path(__file__).resolve().parents[1]


class RevisionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/'tuning'/'supervisor_tuning';self.root.mkdir(parents=True)
        shutil.copytree(ROOT/'data',self.root/'data');shutil.copytree(ROOT/'configs',self.root/'configs')
    def workflow(self,profile='smoke'):
        cfg=read_json(self.root/'configs'/f'{profile}.example.json');cfg.update(openai_model='mock-model',license_reviewed=['gemma4']);write_json(self.root/'configs/run.json',cfg)
        return Workflow(self.root)
    def test_learned_input_has_no_catalog_or_definition(self):
        w=self.workflow();r=w.splits['train'][0]
        msg=messages(r['input'],w.cat,w.prompt,include_catalog=False)
        self.assertEqual(w.prompt,LEARNED_PROMPT);self.assertNotIn('templates',json.loads(msg[1]['content']))
        self.assertNotIn('selections',json.loads(msg[1]['content']));self.assertNotIn('output',json.loads(msg[1]['content']))
        for item in w.cat['templates']:
            self.assertNotIn(item['id'],w.prompt);self.assertNotIn(item['use'],w.prompt)
        self.assertIn('templates',primary_input(r['input'],w.cat))
        self.assertEqual(len(w.cat['templates']),53)
    def test_splits_and_smoke(self):
        w=self.workflow()
        self.assertEqual([len(w.splits[s]) for s in ('train','dev','test')],[3031,398,298])
        self.assertEqual(set(coverage(w.dev,w.cat)['cardinality']),set('01234'))
        self.assertTrue(all(coverage(w.dev,w.cat)['routes'].values()))
        self.assertTrue(coverage(w.dev,w.cat)['contexts']['active_consultation'])
        self.assertTrue(any(r['kind']=='recent_only_extension' for r in w.dev))
        for s,c in w.coverage.items():
            self.assertTrue(all(c['labels'].values()));self.assertTrue(all(c['strategies'].values()));self.assertTrue(all(c['routes'].values()))
            self.assertGreater(c['cardinality']['4'],1)
    def test_official_alternatives_and_protection(self):
        w=self.workflow();rows,meta=load_official(w.data,w.cat)
        self.assertEqual(meta['source_n'],71);self.assertEqual(len(rows),71);self.assertEqual(meta['multiple_accepted'],3);self.assertEqual(meta['skipped'],[])
        r=next(r for r in rows if len(r['accepted_outputs'])>1)
        m=evaluate_records([{**record_fields(r),'predicted':r['accepted_outputs'][1],'json_valid':True}],w.cat)
        self.assertEqual(m['exact_match'],1);self.assertEqual(m['route_accuracy'],1)
        self.assertTrue(all('@' not in t for row in rows for alt in row['accepted_outputs'] for t in ids(alt)))
        self.assertFalse({r['id'] for r in rows}&{r['id'] for r in w.splits['train']})
        with self.assertRaises(ValueError):w._rows('official')
    def test_failure_requires_explicit_approval(self):
        w=self.workflow()
        with self.assertRaises(ValueError):w.exclude_failed('base','qwen8','OOM')
        w.record_failure('base','qwen8',RuntimeError('secret error'))
        with self.assertRaises(ValueError):w.exclude_failed('base','qwen8','')
        self.assertFalse(w.excluded('base','qwen8'));w.exclude_failed('base','qwen8','OOM');self.assertTrue(w.excluded('base','qwen8'))
        self.assertNotIn('secret error',(w.out/'failures.json').read_text())
        self.assertIsNone(w.try_candidate('base','qwen8',lambda: self.fail('Excluded candidate must not execute')))
        write_json(w.out/'shortlist.json',{})
        with self.assertRaises(ValueError):w.exclude_failed('base','qwen8','after freeze')
    def test_training_and_report_workflow_mocked_end_to_end(self):
        w=self.workflow('full');calls=[]
        def mock_local(spec,revision,quantization,adapter,rows,cat,prompt,cfg,out,tag,*,include_catalog=True):
            calls.append(('local',tag,include_catalog,quantization,bool(adapter)))
            self.assertEqual(prompt,w.baseline_prompt if include_catalog else LEARNED_PROMPT)
            self.assertFalse(adapter and include_catalog)
            records=[{**record_fields(r),'predicted':r['output'],'raw':compact(r['output']),'error':None,'json_valid':True,'latency_ms':1} for r in rows]
            result={'signature':{'rows_hash':hash_value(rows),'catalog_hash':hash_value(cat),'prompt_hash':hash_value(prompt),'include_catalog':include_catalog,'revision':revision,'quantization':quantization,'adapter_hash':adapter_digest(adapter) if adapter else None},'metrics':evaluate_records(records,cat),'meta':{'stage_seconds':1,'peak_allocated_gib':1,'peak_reserved_gib':1,'mean_input_tokens':10,'include_catalog':include_catalog},'records':records}
            write_json(Path(out)/f'{tag}_result.json',result);return result
        def mock_train(spec,revision,method,train_rows,dev_rows,cat,prompt,cfg,out,*,final=False,resume=False):
            self.assertEqual(prompt,LEARNED_PROMPT);self.assertFalse({r['id'] for r in train_rows}&{r['id'] for r in w.splits['test']})
            calls.append(('train',final,len(train_rows)));a=Path(out)/'adapter';a.mkdir(parents=True,exist_ok=True);write_json(a/'adapter_config.json',{});(a/'adapter_model.safetensors').write_bytes(b'mock')
            result={'signature':{'final':final,'model':spec,'method':method,'revision':revision,'include_catalog':False,'prompt_hash':hash_value(prompt),'train_hash':hash_value(train_rows)},'train_seconds':2,'peak_allocated_gib':1,'peak_reserved_gib':1,'train_n':len(train_rows),'dev_n':len(dev_rows)}
            write_json(Path(out)/'training_result.json',result);write_json(Path(out)/'loss_history.json',[]);return result
        def mock_api(rows,cat,prompt,out,tag,**kw):
            self.assertEqual(prompt,w.production_prompt if kw['strict'] else w.baseline_prompt)
            calls.append(('api',tag,len(rows)))
            records=[{**record_fields(r),'predicted':r['output'],'raw':compact(r['output']),'error':None,'json_valid':True,'latency_ms':1} for r in rows]
            m=evaluate_records(records,cat);meta={'row_ids':[r['id'] for r in rows],'gold_hash':hash_value([r['output'] for r in rows]),'accepted_hash':hash_value([r.get('accepted_outputs',[r['output']]) for r in rows]),'catalog_hash':hash_value(cat),'prompt_hash':hash_value(prompt),'resolved_model':'mock-revision'}
            for suffix,value in [('predictions',records),('metrics',m),('metadata',meta)]:write_json(Path(out)/f'{tag}_{suffix}.json',value)
            return records,m,meta
        with patch('engine.local_model.evaluate_local',side_effect=mock_local),patch('engine.local_model.train_adapter',side_effect=mock_train),patch('engine.openai_baseline.run_openai_eval',side_effect=mock_api),patch('engine.workflow.load_api_key',return_value='mock-key'),patch.object(w,'_model_revision',return_value='mock-sha'):
            with self.assertRaises(FileNotFoundError):w.final_test('official')
            w.api(strict=False);w.api(strict=True)
            for k in w.model_map:w.base(k)
            shortlist=w.shortlist(confirm=True)['candidates']
            for k in shortlist:w.pilot_train(k,'lora16')
            winner=w.pilot_model(confirm=True)
            for m in ('lora32','qlora16'):w.pilot_train(winner,m)
            w.freeze_final(confirm=True);w.final_train()
            w.final_test();w.final_test('official')
            self.assertEqual(len(w.final_table('test')),5);self.assertEqual(len(w.final_table('official')),4)
            for stage in STAGES:self.assertTrue(stage_report(w,stage).is_file())
            self.assertTrue((w.out/'reports/test_all_templates.csv').is_file());self.assertTrue((w.out/'reports/official_slices.csv').is_file())
            exported=export_adapter(w);self.assertTrue(exported.is_file())
            with tempfile.TemporaryDirectory() as unpack:
                with zipfile.ZipFile(exported) as z:
                    names=set(z.namelist());self.assertIn('inference/engine/run_recovery.py',names)
                    for name in names:
                        if name.startswith('inference/engine/') and name.endswith('.py'):z.extract(name,unpack)
                cmd="from engine.local_model import predict_learned; from engine.primary_data import LEARNED_PROMPT; assert callable(predict_learned)"
                proc=subprocess.run([sys.executable,'-I','-c',"import sys; sys.path.insert(0,sys.argv[1]); "+cmd,str(Path(unpack)/'inference')],cwd=unpack,capture_output=True,text=True)
                self.assertEqual(proc.returncode,0,proc.stderr)
            contract=read_json(w.out/'inference_contract.json');self.assertFalse(contract['include_catalog']);self.assertEqual(contract['system_prompt'],LEARNED_PROMPT)
            self.assertTrue(any(x[:2]==('train',True) and x[2]==3031 for x in calls))
            self.assertTrue(any(x[:2]==('api','openai_strict_official') and x[2]==71 for x in calls))
            self.assertTrue(any(x[:3]==('local','test_base_matched',False) for x in calls))
            self.assertTrue(any(x[:3]==('local','test',False) for x in calls))
            (w.out/'final/adapter/adapter_model.safetensors').write_bytes(b'changed')
            with self.assertRaises(ValueError):export_adapter(w)

if __name__=='__main__':unittest.main()
