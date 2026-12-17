"""v3 결과 규격·질문 평가기·실제 API 어댑터의 오프라인 계약 검사."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from agent.node_agents.fund_agent import OpenAIFundModel, resolve_series, run_fund_agent, run_calculations
from agent.node_agents.fund_agent.runtime.agent import _schema_for
from agent.node_agents.fund_agent.tools import discover_tools
from agent.node_agents.fund_agent.testing.evaluator import (
    load_cases, load_questions, run_case, evaluate, ReplayModel, write_reports,
)


class ResultContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases={c['id']:c for c in load_cases()}

    def replay(self,cid):
        return run_case(self.cases[cid])

    def test_all_reference_cases(self):
        for case in self.cases.values():
            with self.subTest(case=case['id']):
                record=run_case(case)
                self.assertTrue(record['passed'],[c for c in record['checks'] if not c['passed']])

    def test_series_resolves_original_rows(self):
        out=self.replay('S-01')['output'];data=out['data'];series=data['series'][0]
        self.assertEqual(data['result_schema_version'],'fund.v3')
        self.assertEqual(series['point_count'],24)
        self.assertEqual(resolve_series(out,series['series_id']),data['calculations'][0]['data']['schedule'])
        self.assertNotIn('points',series)
        self.assertEqual(series['amount_basis'],'net');self.assertEqual(series['scenario_id'],'s_support')
        self.assertEqual(data['asset_snapshots'][0]['month'],24)
        self.assertEqual(data['asset_snapshots'][0]['asset_fields'],['cash_krw','other_assets_krw','unmatured_principal_krw'])

    def test_series_returns_copy(self):
        out=self.replay('S-01')['output'];s=out['data']['series'][0]
        rows=resolve_series(out,s['series_id']);rows[0]['cash_krw']=-1
        self.assertNotEqual(resolve_series(out,s['series_id'])[0]['cash_krw'],-1)

    def test_series_wrong_scenario_rejected(self):
        out=self.replay('S-01')['output'];s=out['data']['series'][0];s['scenario_id']='other'
        with self.assertRaises(ValueError):resolve_series(out,s['series_id'])

    def test_series_wrong_revision_rejected(self):
        out=self.replay('S-01')['output'];s=out['data']['series'][0];s['plan_revision']=999
        with self.assertRaises(ValueError):resolve_series(out,s['series_id'])

    def test_series_wrong_evidence_rejected(self):
        out=self.replay('S-01')['output'];s=out['data']['series'][0];s['evidence_ref']='wrong'
        with self.assertRaises(ValueError):resolve_series(out,s['series_id'])

    def test_series_wrong_count_rejected(self):
        out=self.replay('S-01')['output'];s=out['data']['series'][0];s['point_count']=25
        with self.assertRaises(ValueError):resolve_series(out,s['series_id'])

    def test_metrics_candidate_specific_and_unique(self):
        out=self.replay('P-01')['output'];m=[x for x in out['data']['metrics'] if x['name']=='gross_maturity_krw']
        self.assertEqual(len(m),3);self.assertEqual(len({x['metric_id'] for x in m}),3)
        self.assertEqual({x['candidate_ref'] for x in m},{f'product/fixture_product/d{i}' for i in range(1,4)})
        self.assertTrue(all(x['as_of']=='2026-11-27' and x['amount_basis']=='gross' for x in m))

    def test_transitive_assumptions_and_evidence(self):
        out=self.replay('B-07')['output'];m=next(x for x in out['data']['metrics'] if x['name']=='monthly_surplus_krw')
        self.assertEqual(m['value_kind'],'assumed');self.assertEqual(m['candidate_ref'],'product/fixture_product/l1')
        self.assertEqual(m['unit'],'KRW/month');self.assertIn('fixture:loan:average',out['evidence_refs'])
        self.assertTrue(any('평균금리' in w for w in out['warnings']))
        p=next(r for r in out['data']['calculations'] if r['alias']=='flow')['provenance']
        self.assertTrue(any('calculation_evidence_ref' in v for v in p))

    def test_blocked_candidate_ref(self):
        out=self.replay('P-02')['output'];issues=out['data']['missing_requirements']
        self.assertEqual(out['status'],'needs_input')
        self.assertTrue(any(x['field']=='base_rate' and x['candidate_refs']==['product/fixture_product/d2'] for x in issues))
        self.assertTrue(all(x.get('candidate_ref')!='product/fixture_product/d2' for x in out['data']['metrics']))

    def test_goal_ref_and_percent(self):
        out=self.replay('G-01')['output'];v=out['data']['goal_results'][0];r=out['data']['calculations'][0]
        self.assertEqual(v['achievement_field'],'achievement_pct');self.assertEqual(v['amount_basis'],'net')
        self.assertEqual(out['data']['calculation_evidence'][v['evidence_ref']]['inputs'][v['target_input_field']],13000000)
        self.assertEqual(r['data'][v['amount_field']],15523515)
        self.assertAlmostEqual(float(r['data']['achievement_pct']),15523515/13000000*100)

    def test_error_has_empty_data_contract(self):
        req=self.cases['F-02']['request'];out=run_calculations(req,[])
        self.assertEqual(out['status'],'failed');self.assertEqual(out['data']['result_schema_version'],'fund.v3')
        self.assertEqual(out['data']['series'],[]);self.assertEqual(out['data']['metrics'],[])

    def test_replay_wrong_tool_not_pass(self):
        case=deepcopy(self.cases['F-02']);case['request']['profile_view']['financial_profile']={'total_assets_krw':100,'total_debt_krw':0}
        case['replay_calls']=[{'name':'calculate_net_worth','arguments':{}}]
        record=run_case(case)
        self.assertFalse(record['passed']);self.assertEqual(record['output']['status'],'completed')
        self.assertTrue(any(c['name']=='required_tools' and not c['passed'] for c in record['checks']))

    def test_tampered_metric_rejected(self):
        r=self.replay('F-02');r['output']['data']['metrics'][0]['value']=-123
        checks=evaluate(r['request'],r['output'],self.cases['F-02']['expected'])
        self.assertTrue(any(x['name']=='metric_source_values' and not x['passed'] for x in checks))

    def test_tampered_accounting_rejected(self):
        r=self.replay('S-01');r['output']['data']['calculations'][0]['data']['schedule'][0]['cash_support_krw']+=100
        checks=evaluate(r['request'],r['output'],self.cases['S-01']['expected'])
        self.assertTrue(any(x['name']=='asset_accounting' and not x['passed'] for x in checks))

    def test_modified_question_general_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'questions.json';p.write_text(json.dumps([{'id':'F-02','question':'월 10만 원씩 2년이면?'}]),encoding='utf-8')
            c=load_questions(p)[0];self.assertNotIn('expected',c);self.assertNotIn('replay_calls',c)
            self.assertEqual(c['request']['objective'],'월 10만 원씩 2년이면?')

    def test_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            record=self.replay('F-02');summary=write_reports(tmp,[record],{'planned':1})
            self.assertEqual(summary['reference_passed'],1);self.assertEqual(summary['llm_calls'],0)
            self.assertTrue((Path(tmp)/'summary.csv').exists());self.assertEqual(json.loads((Path(tmp)/'results.json').read_text(encoding='utf-8'))['records'][0]['case_id'],'F-02')

    def test_expected_values_not_in_context(self):
        case=self.cases['F-02'];replay=ReplayModel(case['replay_calls'])
        orig=replay.invoke
        def checked(messages,config=None):
            context=json.loads(messages[1][1]);self.assertNotIn('expected',context);self.assertNotIn('replay_calls',context)
            self.assertNotIn('12000000',messages[1][1]);return orig(messages,config)
        replay.invoke=checked
        out=run_fund_agent(case['request'],model=replay,as_of=date.fromisoformat(case['as_of']))
        self.assertEqual(out['status'],'completed')


class ApiAdapterTests(unittest.TestCase):
    def test_responses_api_request_and_usage(self):
        case=load_cases()[0];model=OpenAIFundModel('fake-key-for-mock','fixture-model')
        response={'status':'completed','output':[{'type':'function_call','name':'calculate_savings_principal','call_id':'c1','arguments':json.dumps({'arguments':{'monthly_contribution_krw':{'quote':'50만 원'},'term_months':{'quote':'2년'}}})}], 'usage':{'input_tokens':100,'output_tokens':10,'total_tokens':110,'input_tokens_details':{'cached_tokens':2},'output_tokens_details':{'reasoning_tokens':3}}}
        def fake_urlopen(req,timeout):
            payload=json.loads(req.data);self.assertEqual(payload['model'],'fixture-model');self.assertFalse(payload['store']);self.assertEqual(payload['tool_choice'],'required')
            # Scoped tools are registered for trusted server jobs and replay, not for model calls.
            server_only = {
                'calculate_scoped_goal_funding', 'calculate_scoped_goal_debt',
                'calculate_scoped_reallocation', 'calculate_scoped_housing_cost',
            }
            registered = set(discover_tools())
            self.assertLessEqual(server_only, registered)
            expected = (registered - server_only) | {'request_missing_inputs'}
            exposed = [t['name'] for t in payload['tools']]
            self.assertCountEqual(exposed, expected)
            self.assertTrue(server_only.isdisjoint(exposed))
            self.assertTrue(all(t['strict'] is False for t in payload['tools']))
            self.assertNotIn('expected',json.loads(payload['input']));self.assertNotIn('12000000',payload['input']);return io.BytesIO(json.dumps(response).encode())
        with patch('agent.node_agents.fund_agent.llm.openai_api.urlopen',side_effect=fake_urlopen):
            record=run_case(case,model,mode='real')
        self.assertTrue(record['passed']);self.assertEqual(record['llm_calls'],1);self.assertEqual(record['usage']['total_tokens'],110)
        self.assertEqual(record['usage']['cached_input_tokens'],2);self.assertEqual(model.last_calls[0]['name'],'calculate_savings_principal')

    def test_api_error_no_fallback(self):
        case=load_cases()[0];model=OpenAIFundModel('fake-key','fixture')
        with patch('agent.node_agents.fund_agent.llm.openai_api.urlopen',side_effect=HTTPError('https://api.openai.com',401,'private',{},None)):
            record=run_case(case,model,mode='real')
        self.assertEqual(record['status'],'error');self.assertEqual(record['output']['status'],'failed')
        self.assertFalse(record['passed']);self.assertEqual(record['llm_calls'],1);self.assertNotIn('fake-key',json.dumps(record))

    def test_schema_json_serializable(self):
        for s in discover_tools().values():
            json.dumps(_schema_for(s),ensure_ascii=False,allow_nan=False)



class PackageLayoutTests(unittest.TestCase):
    """폴더 이동으로 인해 공개 진입점 및 backend/.env 경로가 깨지지 않는지 검사."""

    def test_backend_env_path(self):
        backend = Path(__file__).resolve().parents[1]
        with patch.dict(os.environ, {'OPENAI_API_KEY':'mock-key','OPENAI_MODEL':'mock-model'}), patch('dotenv.load_dotenv') as load:
            model = OpenAIFundModel.from_env()
        load.assert_called_once_with(backend / '.env', override=False)
        self.assertEqual(model.model, 'mock-model')
        self.assertEqual(model.calls, 0)

    def test_public_entry_is_runtime_agent(self):
        from agent.node_agents.fund_agent import make_fund_binding, run_fund_agent as public_run
        from agent.node_agents.fund_agent.runtime.agent import make_fund_binding as runtime_bind
        self.assertIs(public_run, run_fund_agent)
        self.assertIs(make_fund_binding, runtime_bind)

    def test_direct_console_replay_from_other_directory(self):
        case = next(c for c in load_cases() if c['id'] == 'F-02')
        script = Path(__file__).resolve().parents[1] / 'agent/node_agents/fund_agent/fund_agent_main.py'
        with tempfile.TemporaryDirectory() as tmp:
            payload = Path(tmp) / 'request.json'
            calls = Path(tmp) / 'calls.json'
            payload.write_text(json.dumps(case['request'], ensure_ascii=False), encoding='utf-8')
            calls.write_text(json.dumps(case['replay_calls'], ensure_ascii=False), encoding='utf-8')
            proc = subprocess.run([sys.executable, str(script), '--input', str(payload), '--calls', str(calls)],
                                  cwd=tmp, capture_output=True, encoding='utf-8',
                                  env={**os.environ, 'PYTHONIOENCODING':'utf-8'}, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(result['status'], 'completed')
            self.assertTrue(all(c['passed'] for c in evaluate(case['request'], result, case['expected'])))

    def test_module_entrypoint(self):
        backend = Path(__file__).resolve().parents[1]
        proc = subprocess.run([sys.executable, '-m', 'agent.node_agents.fund_agent', '--help'],
                              cwd=backend, capture_output=True, encoding='utf-8',
                              env={**os.environ, 'PYTHONIOENCODING':'utf-8'}, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('--upstream', proc.stdout)

if __name__=='__main__':unittest.main()
