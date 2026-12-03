"""Offline fixture tests; no DB/LLM/API calls or production logs."""
from __future__ import annotations
import csv
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from .collector import build_tables
from .excel_exporter import write_report
from .runtime import invoke_with_evaluation
from .trace import CONFIG_KEY, capture, finish, start
from .neo4j_lookup import parse_ref, QUERY


def fixture():
    identity={'task_id':'task_1','run_id':'run_1','scenario_id':'scenario_1','plan_revision':1}
    p='fss:deposit:000000123456'; ref='neo4j:FinancialProduct:fss%3Adeposit%3A000000123456#product_name'
    hit={'domain':'product','source_id':p,'name':'Example A','category':'deposit','key_attributes':{'rate_options':[{'rate_option_id':'rate-1','disclosure_id':'disc-1','base_rate':{'value':3.2,'unit':'%/year','evidence_ref':'e-1'}}]},'evidence_refs':[ref,'e-1']}
    second={**hit,'source_id':'product-b','name':'Example B','evidence_refs':['e-2'],'key_attributes':{}}
    third={**second,'source_id':'product-c','name':'Example C','evidence_refs':['e-3']}
    c={'candidate_id':'product:'+p,'product_id':p,'name':'Example A','rank':1,'key_attributes':hit['key_attributes'],'evidence_refs':[ref,'e-1'],'selected_rate_option_id':'rate-1'}
    cref={'source_task_id':'task_1','source_run_id':'run_1','candidate_id':'product:'+p}
    f={'task_id':'fund_1','run_id':'fund_run','scenario_id':'scenario_1','status':'completed','data':{'calculations':[], 'calculation_evidence':{'calc:1':{'tool':'deposit','result_alias':'deposit','inputs':{'account_number':'secret'},'provenance':[{'candidate_ref':'task_1/run_1/product:'+p,'evidence_refs':['e-1']}]}}}}
    state={'consultation_id':'consultation_fixture','turn_id':'turn_1','execution_plan':{'tasks':[{**identity,'agent':'product'},{'task_id':'fund_1','run_id':'fund_run','agent':'fund'}]},
      'agent_results':{'task_1':{**identity,'status':'completed','data':{'mode':'recommendations','candidates':[c],'facts':[],'search_meta':{}}},'fund_1':f},
      'review_results':{'task_1':{'target_run_id':'run_1','evidence':{'status':'passed'},'reflection':{'status':'passed'}}},
      'workflow_report':{'status':'completed','response':{'answer':'=test answer for 010-1234-5678','candidate_cards':[{'ref':cref}]}},
      'final_advice':{'validation':'passed','sections':[{'candidate_refs':[cref],'evidence_refs':['e-1'],'metrics':[{'source_task_id':'fund_1','source_run_id':'fund_run','evidence_ref':'calc:1'}]}]}}
    token=start(); config={'configurable':{CONFIG_KEY:token}}
    capture(config,identity,'product','retrieved',[hit,second,third]);capture(config,identity,'product','reviewed',[hit,second]);traces=finish(token)
    return {'messages':[{'type':'human','content':'Please check alice@example.com'}]},state,traces,p,ref


def fake_lookup(ids):
    return [{'label':label,'node_id':i,'lookup_status':'FOUND' if label!='Evidence' or i=='e-1' else 'NOT_FOUND','lookup_at':'2026-12-03T00:00:00+00:00',
             'record':{'product_name':'Example A','semantic_embedding':[1,2,3],'long_text':'x'*35000} if label=='FinancialProduct' else {'base_rate':3.2},'related':{}}
            for label,values in ids.items() for i in sorted(values)]


class EvaluationTest(unittest.TestCase):
    def test_stages_and_exact_refs(self):
        initial,state,traces,p,ref=fixture(); tables=build_tables(initial,state,traces,fake_lookup)
        by={r['source_id']:r for r in tables['02_검색근거추적']}
        self.assertEqual((by[p]['retrieved'],by[p]['reviewed'],by[p]['selected'],by[p]['fund_used'],by[p]['final_used']),('YES',)*5)
        self.assertEqual((by['product-b']['retrieved'],by['product-b']['reviewed'],by['product-b']['selected']),('YES','YES','NO'))
        self.assertEqual(by['product-c']['reviewed'],'NO');self.assertEqual(by['product-b']['final_used'],'UNKNOWN')
        self.assertEqual(by[p]['evidence_task_review'],'passed'); self.assertIn('e-1',by[p]['final_evidence_refs'])
        self.assertEqual(parse_ref(ref),('FinancialProduct',p,'product_name'))
        self.assertIn('UNION ALL',QUERY);self.assertNotIn(p,QUERY)
        self.assertTrue(any(r['node_id']==ref and r['source_value']=='Example A' for r in tables['06_근거원본']))
        self.assertTrue(all(r['gold_label'] is None for r in tables['07_골드셋평가']))
        self.assertNotIn('alice@example.com',tables['01_상담기록'][0]['question'])
    def test_excel_csv_and_overflow(self):
        from openpyxl import load_workbook
        initial,state,traces,p,ref=fixture();tables=build_tables(initial,state,traces,fake_lookup)
        with tempfile.TemporaryDirectory() as td:
            x,c=write_report(tables,Path(td)); x2,c2=write_report(tables,Path(td))
            self.assertNotEqual(x,x2);self.assertTrue(x.exists());self.assertTrue(c.read_bytes().startswith(b'\xef\xbb\xbf'))
            w=load_workbook(x);self.assertEqual(len(w.sheetnames),8);self.assertEqual(w['02_검색근거추적'].max_row,4)
            self.assertEqual(w['01_상담기록']['F2'].data_type,'s');self.assertNotIn('010-1234-5678',w['01_상담기록']['F2'].value)
            self.assertTrue(any(p==cell.value for row in w['02_검색근거추적'].iter_rows() for cell in row))
            self.assertNotIn('semantic_embedding',str([cell.value for row in w['04_금융상품원본'].iter_rows() for cell in row]))
            self.assertEqual(w['08_긴텍스트'].cell(2,3).data_type,'s'); w.close()
            with c.open(encoding='utf-8-sig',newline='') as f: self.assertEqual(len(list(csv.DictReader(f))),3)
    def test_production_and_error_isolation(self):
        state={'turn_id':'x'}; cfg={'configurable':{'supervisor_ports':None}}
        def invoke(s,config): return {'phase':'completed','config':config}
        with patch.dict(os.environ,{'APP_ENV':'production'}),patch('agent.tests.dev_evaluation.collector.export_turn') as export:
            self.assertNotIn(CONFIG_KEY,invoke_with_evaluation(invoke,state,cfg)['config']['configurable']);export.assert_not_called()
        with patch.dict(os.environ,{'APP_ENV':'development'}),patch('agent.tests.dev_evaluation.collector.export_turn',side_effect=OSError('private')) as export:
            self.assertEqual(invoke_with_evaluation(invoke,state,cfg)['phase'],'completed');export.assert_called_once()
        self.assertNotIn(CONFIG_KEY,cfg['configurable'])
    def test_missing_trace_and_failed_answer(self):
        initial,state,_,p,_=fixture();state['final_advice']['validation']='rejected';tables=build_tables(initial,state,{},fake_lookup)
        r=tables['02_검색근거추적'][0];self.assertEqual(r['retrieved'],'UNKNOWN');self.assertEqual(r['final_used'],'UNKNOWN')
    def test_no_results(self):
        tables=build_tables({}, {'phase':'failed'}, {},fake_lookup);self.assertEqual(len(tables['01_상담기록']),1);self.assertFalse(tables['02_검색근거추적'])

if __name__=='__main__': unittest.main()
