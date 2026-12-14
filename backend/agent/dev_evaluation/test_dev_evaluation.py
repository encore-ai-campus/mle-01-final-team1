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
      'review_results':{'task_1':{'target_run_id':'run_1','acceptance':{'status':'passed','issues':[]}}},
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
        self.assertEqual(by[p]['acceptance_task_review'],'passed')
        self.assertEqual(by[p]['evidence_task_review'],'UNKNOWN')
        self.assertEqual(by[p]['reflection_task_review'],'UNKNOWN')
        self.assertIn('e-1',by[p]['final_evidence_refs'])
        reviews = [r for r in tables['03_중간최종근거'] if r['stage']=='ACCEPTANCE']
        self.assertTrue(any(r['task_id']=='task_1' and r['run_id']=='run_1' and r['status']=='passed' for r in reviews))
        self.assertFalse(any(r['stage'] in {'EVIDENCE','REFLECTION'} for r in tables['03_중간최종근거']))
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
            w=load_workbook(x);self.assertEqual(len(w.sheetnames),10);self.assertEqual(w.sheetnames[0],'00_정리');self.assertIn('08_노드상태추적',w.sheetnames);self.assertEqual(w['02_검색근거추적'].max_row,4)
            self.assertEqual(w['01_상담기록']['F2'].data_type,'s');self.assertNotIn('010-1234-5678',w['01_상담기록']['F2'].value)
            self.assertTrue(any(p==cell.value for row in w['02_검색근거추적'].iter_rows() for cell in row))
            self.assertNotIn('semantic_embedding',str([cell.value for row in w['04_금융상품원본'].iter_rows() for cell in row]))
            self.assertEqual(w['09_긴텍스트'].cell(2,3).data_type,'s'); w.close()
            with c.open(encoding='utf-8-sig',newline='') as f: self.assertEqual(len(list(csv.DictReader(f))),3)
    def test_production_and_error_isolation(self):
        state={'turn_id':'x'}; cfg={'configurable':{'supervisor_ports':None}}
        def invoke(s,config): return {'phase':'completed','config':config}
        with patch.dict(os.environ,{'APP_ENV':'production'}),patch('agent.dev_evaluation.collector.export_turn') as export:
            self.assertNotIn(CONFIG_KEY,invoke_with_evaluation(invoke,state,cfg)['config']['configurable']);export.assert_not_called()
        with patch.dict(os.environ,{'APP_ENV':'development'}),patch('agent.dev_evaluation.collector.export_turn',side_effect=OSError('private')) as export:
            self.assertEqual(invoke_with_evaluation(invoke,state,cfg)['phase'],'completed');export.assert_called_once()
        self.assertNotIn(CONFIG_KEY,cfg['configurable'])
    def test_missing_trace_and_failed_answer(self):
        initial,state,_,p,_=fixture();state['final_advice']['validation']='rejected';tables=build_tables(initial,state,{},fake_lookup)
        r=tables['02_검색근거추적'][0];self.assertEqual(r['retrieved'],'UNKNOWN');self.assertEqual(r['final_used'],'UNKNOWN')
    def test_no_results(self):
        tables=build_tables({}, {'phase':'failed'}, {},fake_lookup);self.assertEqual(len(tables['01_상담기록']),1);self.assertFalse(tables['02_검색근거추적'])

class SummaryTest(unittest.TestCase):
    def test_followup_history(self):
        from .summary_sheet import build_history
        messages=[{'type':'human','content':'이전 완료 질문'}, {'type':'ai','content':'이전 답변'},
                  {'type':'human','content':'적금 추천'}, {'type':'ai','content':'월 납입액은?'},
                  {'type':'human','content':'50만 원'}, {'type':'ai','content':'기간은?'},
                  {'type':'human','content':'2년'}]
        initial={'messages':messages,'phase':'waiting_for_user','consultation_context':{'original_query':'적금 추천'}}
        history=build_history(initial,{})
        self.assertEqual([t for _,t in history['events']],['적금 추천','월 납입액은?','50만 원','기간은?','2년'])
        self.assertIsNone(history['notice'])
        initial['phase']='planning'; initial['consultation_context']={'original_query':'2년'}
        self.assertEqual(build_history(initial,{})['events'],[('최초 질문','2년')])

    def test_bounded_history(self):
        from .summary_sheet import build_history
        history=build_history({'phase':'waiting_for_user','consultation_context':{'original_query':'적금 추천'},
                               'messages':[{'type':'human','content':'50만 원'}]}, {})
        self.assertEqual(history['events'],[('최초 질문','적금 추천'),('추가 답변','50만 원')])
        self.assertTrue(history['notice'])

    def test_form_input_conditions(self):
        from .summary_sheet import build_history
        initial={'phase':'waiting_for_user','consultation_context':{'original_query':'적금 추천',
                 'facts':{'monthly_contribution_krw':{'source':'user_reported','value':500000},
                          'term_months':{'source':'user_reported','value':24},
                          'age':{'source':'user_reported','value':20},
                          'initial_savings_krw':{'source':'derived','value':0}}},
                 'messages':[{'type':'human','content':'적금 추천'},{'type':'ai','content':'금액과 기간은?'},
                             {'type':'human','content':'추가 질문에 대한 답변입니다.'}]}
        self.assertEqual(build_history(initial,{})['conditions'],'월 저축 가능액 500,000원 · 기간 24개월')
        initial['scenario_state']={'scenarios':[{'id':'a'}]}
        self.assertEqual(build_history(initial,{})['conditions'],'')

    def test_summary_failure_keeps_audit(self):
        from openpyxl import load_workbook
        initial,state,traces,_,_=fixture(); tables=build_tables(initial,state,traces,fake_lookup)
        with tempfile.TemporaryDirectory() as td,patch('agent.dev_evaluation.summary_sheet.add_summary_sheet',side_effect=ValueError('invalid summary')):
            x,c=write_report(tables,Path(td)); self.assertTrue(x.exists());self.assertTrue(c.exists())
            w=load_workbook(x);self.assertEqual(w.sheetnames[0],'01_상담기록');w.close()

    def test_summary_export(self):
        from .summary_sheet import build_history
        from openpyxl import load_workbook
        initial,state,traces,p,ref=fixture()
        initial={'phase':'waiting_for_user','consultation_context':{'original_query':'적금 추천'},
                 'messages':[{'type':'human','content':'적금 추천'},{'type':'ai','content':'월 납입액은?'},
                             {'type':'human','content':'50만 원'}]}
        tables=build_tables(initial,state,traces,fake_lookup)
        with tempfile.TemporaryDirectory() as td:
            x,c=write_report(tables,Path(td),history=build_history(initial,state))
            w=load_workbook(x); self.assertEqual(w.active.title,'00_정리')
            sheet=w['00_정리']; values=[c.value for row in sheet for c in row if c.value is not None]
            self.assertIn('적금 추천',values);self.assertIn('월 납입액은?',values);self.assertIn('50만 원',values)
            self.assertIn('Example A',values);self.assertTrue(any('test answer' in str(v) for v in values))
            self.assertFalse(any(c.data_type=='f' for row in sheet for c in row))
            self.assertEqual(w['02_검색근거추적'].max_row,4);w.close()

class SummaryCSVTest(unittest.TestCase):
    def test_automatic_export_and_candidate_order(self):
        from .summary_sheet import build_history, SUMMARY_HEADERS
        initial,state,traces,p,_=fixture()
        initial={'phase':'waiting_for_user','consultation_context':{'original_query':'적금 추천'},
                 'messages':[{'type':'human','content':'이전 완료 질문'},{'type':'ai','content':'이전 답변'},
                             {'type':'human','content':'적금 추천'},{'type':'ai','content':'월 납입액은?'},
                             {'type':'human','content':'50만 원'},{'type':'ai','content':'기간은?'},
                             {'type':'human','content':'2년'}]}
        tables=build_tables(initial,state,traces,fake_lookup)
        with tempfile.TemporaryDirectory() as td:
            x,c=write_report(tables,Path(td),history=build_history(initial,state))
            dest=x.with_name(x.stem+'_summary.csv')
            self.assertTrue(dest.exists());self.assertTrue(dest.read_bytes().startswith(b'\xef\xbb\xbf'))
            with dest.open(encoding='utf-8-sig',newline='') as f:
                reader=csv.DictReader(f);self.assertEqual(tuple(reader.fieldnames),SUMMARY_HEADERS);records=list(reader)
            flow=[(r['구분'],r['내용 / 자료명']) for r in records if r['구분'] in ('최초 질문','추가 확인','추가 답변')]
            self.assertEqual(flow,[('최초 질문','적금 추천'),('추가 확인','월 납입액은?'),('추가 답변','50만 원'),('추가 확인','기간은?'),('추가 답변','2년')])
            candidates=[r for r in records if r['구분']=='검색 자료']
            self.assertEqual(len(candidates),3);self.assertEqual(candidates[0]['자료 ID'],p)
            self.assertEqual(candidates[0]['선정'],'선정 1');self.assertEqual(candidates[0]['계산 근거'],'확인')
            self.assertEqual(candidates[0]['최종 활용'],'확인');self.assertEqual(candidates[1]['선정'],'미선정')
            self.assertEqual(candidates[1]['최종 활용'],'미확인')
            answer=next(r['내용 / 자료명'] for r in records if r['구분']=='최종 답변')
            self.assertTrue(answer.startswith("'=test answer"));self.assertNotIn('010-1234-5678',answer)
            self.assertTrue(x.exists());self.assertTrue(c.exists())

    def test_waiting_turn_keeps_old_logs_and_final_turn_writes_summary(self):
        tables=build_tables({}, {'phase':'waiting_for_user','workflow_report':{'status':'waiting_for_user','response':{'answer':'기간은?'}}}, {}, fake_lookup)
        with tempfile.TemporaryDirectory() as td:
            x,c=write_report(tables,Path(td));self.assertTrue(x.exists());self.assertTrue(c.exists())
            self.assertFalse(x.with_name(x.stem+'_summary.csv').exists())
            tables['01_상담기록'][0].update(status='completed',final_answer='완료')
            x,c=write_report(tables,Path(td),history={'events':[('최초 질문','추천'),('추가 확인','기간은?'),('추가 답변','2년')]})
            self.assertEqual(len(list(Path(td).rglob('*_summary.csv'))),1)
            self.assertTrue(x.with_name(x.stem+'_summary.csv').exists())

    def test_summary_csv_independent_of_excel(self):
        import builtins
        real_import=builtins.__import__
        def deny_excel(name,*args,**kwargs):
            if name=='openpyxl' or name.startswith('openpyxl.'):
                raise ModuleNotFoundError('mock missing openpyxl')
            return real_import(name,*args,**kwargs)
        tables=build_tables({}, {'phase':'failed'}, {}, fake_lookup)
        with tempfile.TemporaryDirectory() as td,patch('builtins.__import__',side_effect=deny_excel):
            with self.assertRaises(ModuleNotFoundError): write_report(tables,Path(td))
            self.assertEqual(len(list(Path(td).rglob('*_summary.csv'))),1)
            self.assertFalse(list(Path(td).rglob('*.tmp')))

    def test_summary_csv_failure_keeps_old_logs(self):
        tables=build_tables({}, {'phase':'failed'}, {}, fake_lookup)
        with tempfile.TemporaryDirectory() as td,patch('agent.dev_evaluation.summary_sheet.write_summary_csv',side_effect=OSError('mock')):
            x,c=write_report(tables,Path(td));self.assertTrue(x.exists());self.assertTrue(c.exists())
            self.assertFalse(list(Path(td).rglob('*_summary.csv')))

    def test_runtime_hook_produces_one_summary_after_clarifications(self):
        from .trace import enabled
        initial={'consultation_id':'consultation_fixture','turn_id':'turn_fixture','phase':'waiting_for_user',
                 'messages':[{'type':'human','content':'적금 추천'},{'type':'ai','content':'기간은?'},
                             {'type':'human','content':'2년'}],
                 'consultation_context':{'original_query':'적금 추천'}}
        result={'consultation_id':'consultation_fixture','turn_id':'turn_fixture','phase':'completed',
                'workflow_report':{'status':'completed','response':{'answer':'최종 답변'}},'final_advice':{'validation':'passed'}}
        cfg={'configurable':{}}
        with tempfile.TemporaryDirectory() as td:
            def redirected(tables, *, history=None): return write_report(tables,Path(td),history=history)
            with patch.dict(os.environ,{'APP_ENV':'development'}),patch('agent.dev_evaluation.excel_exporter.write_report',side_effect=redirected):
                self.assertTrue(enabled())
                self.assertIs(invoke_with_evaluation(lambda s,config:result,initial,cfg),result)
                summaries=list(Path(td).rglob('*_summary.csv'));self.assertEqual(len(summaries),1)
                with summaries[0].open(encoding='utf-8-sig',newline='') as f: records=list(csv.DictReader(f))
                self.assertIn(('최초 질문','적금 추천'),[(r['구분'],r['내용 / 자료명']) for r in records])
                self.assertIn(('추가 답변','2년'),[(r['구분'],r['내용 / 자료명']) for r in records])
                self.assertIn(('최종 답변','최종 답변'),[(r['구분'],r['내용 / 자료명']) for r in records])
            with patch.dict(os.environ,{'APP_ENV':'production'}),patch('agent.dev_evaluation.excel_exporter.write_report',side_effect=redirected) as export:
                invoke_with_evaluation(lambda s,config:result,initial,cfg);export.assert_not_called()
                self.assertEqual(len(list(Path(td).rglob('*_summary.csv'))),1)

if __name__=='__main__': unittest.main()
