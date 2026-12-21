import io
import json
import tempfile
import unittest
from pathlib import Path
from engine.primary_data import (load_catalog,read_json,validate_rows,check_isolation,validate_decision,parse_decision,primary_input,encode_training_row,output_prompt,evaluate_records,equivalent,routing_schema,hash_file,stratified_subset)
from engine.openai_baseline import predict_openai,run_openai_eval

DATA=Path(__file__).resolve().parents[1]/'data';CAT,PROMPT=load_catalog(DATA/'catalog.json',DATA/'selection_instructions.txt')
ROWS={s:read_json(DATA/(s+'.json')) for s in ('train','dev','test')}

def decision(*ids,route='template'):return {'route':route,'selections':[{'template_id':x} for x in ids]}

class Tests(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(len(CAT['templates']),53);self.assertEqual(len(CAT['strategy_ids']),15)
        self.assertEqual(routing_schema(CAT),read_json(DATA/'routing_schema.json'))
    def test_all_rows_and_splits(self):
        for s,rows in ROWS.items():
            self.assertEqual(validate_rows(rows,CAT),rows)
            self.assertEqual(len({t['template_id'] for r in rows for t in r['output']['selections']}),53)
            self.assertEqual(hash_file(DATA/(s+'.json')),read_json(DATA/'dataset_manifest.json')['splits'][s]['sha256'])
        self.assertEqual(check_isolation(ROWS,set(read_json(DATA/'protected_fingerprints.json')['hashes']))['rows'],3648)
    def test_bad_contracts(self):
        for bad in [decision('custom'),decision('product_lookup','product_lookup'),decision('contract_switch','loan_refinance'),decision('general@keep'),decision(route='template'),decision('general',route='clarify'),decision('general','product_lookup','policy_lookup','savings_principal','cashflow_calculation'),{'route':'template','selections':[{'template_id':'general','scenario_branch':'keep'}]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):validate_decision(bad,CAT)
    def test_invalid_raw(self):
        for raw in ['```json\n{}\n```','{"route":"clarify","route":"adaptive","selections":[]}','not json','{"route":"clarify","selections":[],"extra":1}']:
            with self.subTest(raw=raw),self.assertRaises(ValueError):parse_decision(raw,CAT)
    def test_order_and_control(self):
        self.assertTrue(equivalent(decision('policy_search','product_lookup'),decision('product_lookup','policy_search')))
        self.assertTrue(equivalent(decision(route='clarify'),decision(route='clarify')))
        self.assertFalse(equivalent(None,decision(route='clarify')))
    def test_input_projection(self):
        inp={'question':'같은 상담 계속','recent':[{'role':'user','content':str(i)} for i in range(9)]+[{'role':'user','content':'같은 상담 계속'}], 'active_consultation':{'template_ids':['general'],'objective':'개념 설명','scenarios':[]}}
        p=primary_input(inp,CAT);self.assertEqual(len(p['recent']),4);self.assertEqual(p['recent'][-1]['content'],'8');self.assertEqual(set(p),{'question','recent','templates','active_consultation'})
        self.assertNotIn('output',p)
    def test_mask(self):
        class Fake:
            eos_token_id=9
            def apply_chat_template(self,*a,**kw):return [1,2,3]
            def encode(self,*a,**kw):return [4,5]
        r=encode_training_row(ROWS['train'][0],Fake(),CAT,output_prompt(PROMPT,CAT),20,8)
        self.assertEqual(r['labels'],[-100,-100,-100,4,5,9]);self.assertEqual(r['input_ids'],[1,2,3,4,5,9])
        with self.assertRaises(ValueError):encode_training_row(ROWS['train'][0],Fake(),CAT,PROMPT,5,8)
    def test_metrics_invalid_no_credit(self):
        r=[{'id':'1','expected':decision('product_lookup'),'predicted':decision('product_lookup'),'latency_ms':10,'json_valid':True}, {'id':'2','expected':decision('contract_switch'),'predicted':None,'error':'INVALID_JSON','latency_ms':20,'json_valid':False}, {'id':'3','expected':decision(route='clarify'),'predicted':None,'error':'INVALID_JSON','latency_ms':30,'json_valid':False}]
        m=evaluate_records(r,CAT);self.assertAlmostEqual(m['exact_match'],1/3);self.assertAlmostEqual(m['valid_rate'],1/3);self.assertEqual(m['strategy_positive_exact'],0);self.assertEqual(m['latency_p95_ms'],30)
    def test_api_wire(self):
        row=ROWS['dev'][0]
        def opener(req,timeout):
            b=json.loads(req.data);self.assertEqual(b['text']['format']['schema'],routing_schema(CAT));self.assertEqual(b['instructions'],PROMPT);self.assertNotIn('output',json.loads(b['input']));self.assertFalse(b['store'])
            return io.BytesIO(json.dumps({'model':'test-revision','status':'completed','output':[{'content':[{'type':'output_text','text':json.dumps(row['output'])}]}],'usage':{'input_tokens':123,'output_tokens':10,'total_tokens':133}}).encode())
        r=predict_openai(row['input'],CAT,PROMPT,model='test',api_key='never-persist-this',opener=opener)
        self.assertTrue(equivalent(r['predicted'],row['output']));self.assertEqual(r['usage']['total_tokens'],133)
    def test_api_reasoning_override(self):
        row=ROWS['dev'][0]
        def opener(req,timeout):
            b=json.loads(req.data);self.assertEqual(b['reasoning'],{'effort':'low'})
            return io.BytesIO(json.dumps({'model':'test-revision','status':'completed','output':[{'content':[{'type':'output_text','text':json.dumps(row['output'])}]}]}).encode())
        r=predict_openai(row['input'],CAT,PROMPT,model='test',api_key='test',reasoning_effort='low',opener=opener)
        self.assertTrue(equivalent(r['predicted'],row['output']))
    def test_api_incomplete(self):
        def opener(req,timeout):return io.BytesIO(b'{"model":"test","status":"incomplete","output":[]}')
        r=predict_openai(ROWS['dev'][0]['input'],CAT,PROMPT,model='test',api_key='secret',opener=opener);self.assertIsNone(r['predicted']);self.assertEqual(r['error'],'OPENAI_INCOMPLETE')
    def test_api_journal_resume(self):
        calls=[];rows=ROWS['dev'][:2]
        def opener(req,timeout):
            i=len(calls);calls.append(i);return io.BytesIO(json.dumps({'model':'fixed','status':'completed','output':[{'content':[{'type':'output_text','text':json.dumps(rows[i]['output'])}]}],'usage':{}}).encode())
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);_,m,_=run_openai_eval(rows,CAT,PROMPT,out,'test',model='test',api_key='do-not-store',opener=opener);self.assertEqual(m['exact_match'],1)
            _,m,_=run_openai_eval(rows,CAT,PROMPT,out,'test',model='test',api_key='do-not-store',opener=opener);self.assertEqual(len(calls),2);self.assertNotIn('do-not-store',(out/'test_journal.json').read_text())
            with self.assertRaises(ValueError):run_openai_eval(rows,CAT,PROMPT,out,'test',model='changed',api_key='do-not-store',opener=opener)
    def test_subset(self):
        a=stratified_subset(ROWS['dev'],12);b=stratified_subset(ROWS['dev'],12);self.assertEqual(a,b);self.assertEqual(len(a),12)

if __name__=='__main__':unittest.main()
