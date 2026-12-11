"""Framework tests only; the actual agents are exercised through the evaluation menu."""
import json
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent_test.common import schema, runner, catalog, bootstrap
from agent_test.common.metrics import check, exact, na, set_metrics, ranked_metrics, aggregate, MISSING
from agent_test.common.report import classify, record, report
from agent_test.common.options import Options
from agent_test.common.search_eval import candidate_id
from agent_test.common.judge import semantic_checks


class MetricsTests(unittest.TestCase):
    def test_ranking(self):
        m=ranked_metrics(['B','C','D'],['B','C','D','E'],['B'],grades={'B':3,'C':2,'D':1,'E':1})
        self.assertEqual(m['recall@3'],.75); self.assertEqual(m['precision@3'],1)
        self.assertEqual(m['optimal_hit@1'],1); self.assertAlmostEqual(m['ndcg@3'],1)
        self.assertEqual(ranked_metrics(['B','B','A'],['B'],['B'])['precision@3'],1/3)
        self.assertIsNone(ranked_metrics(['B'],['B'],['B'],complete=False)['recall@3'])
        self.assertIsNone(ranked_metrics([],[])['precision@3'])
    def test_required_optional(self):
        m=set_metrics(['a','optional'],['a'],['optional']); self.assertEqual(m['f1'],1)
        self.assertEqual(set_metrics(['bad'],['a'])['f1'],0)
        self.assertEqual(set_metrics([],[])['f1'],1)
    def test_weight_na(self):
        score,_=aggregate([check('a','x',True),na('b','y','no result')],{'x':30,'y':70})
        self.assertEqual(score,100)
        self.assertEqual(exact('a','x',MISSING,None)['status'],'fail')
    def test_candidate_id(self):
        self.assertEqual(candidate_id({'ref':{'candidate_id':'product:fss:saving:123'}},'product'),'fss:saving:123')
    def test_no_judge_no_score(self):
        c={'question':'q','input':{},'expected':{}}
        checks,obs=semantic_checks(c,{},[{'id':'a','group':'g','description':'test'}],enabled=False)
        self.assertEqual(checks[0]['status'],'review');self.assertIsNone(checks[0]['score']);self.assertEqual(obs['judge_calls'],0)


class GoldenTests(unittest.TestCase):
    def test_all_pairs_and_weights(self):
        for a in schema.AGENTS:
            with self.subTest(agent=a):
                cases=schema.load_cases(a);self.assertTrue(cases);self.assertEqual(len(cases),len({c['case_id'] for c in cases}));self.assertEqual(sum(schema.load_metrics(a)['weights'].values()),100)
                for c in cases:
                    self.assertFalse(set(c['input'])&{'expected','forbidden','evaluation'})
    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):schema._index([{'case_id':'A'},{'case_id':'A'}],'test')
    def test_import_preserves_existing(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(bootstrap,'ROOT',Path(tmp)):
            pair=({'case_id':'X'},{'case_id':'X','expected':{}})
            self.assertEqual(bootstrap._pair('supervisor',[pair],'source')['status'],'imported')
            self.assertEqual(bootstrap._pair('supervisor',[({'case_id':'Y'},{'case_id':'Y'})],'source')['status'],'preserved')
            self.assertEqual(schema.read(Path(tmp)/'supervisor/golden_set/imported_questions.json')[0]['case_id'],'X')
    def test_catalog_builder_ties_and_exclusion(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(catalog,'ROOT',Path(tmp)):
            p=Path(tmp)/'judgments.json'
            rows=[{'id':i,'eligibility':e,'relevant':r,'availability':'active','ranking_value':v,'review_evidence':'fixture proof'} for i,e,r,v in [('A','eligible',True,4),('B','needs_check',True,4),('C','eligible',True,3),('D','ineligible',False,9)]]
            schema.write(p,{'domain':'product','case_id':'TEST','question':'test','input':{},'judgments':rows,'data_version':'snapshot','evaluation_as_of':'2026-11-30','ranking_direction':'desc','relevance_set_complete':True})
            result=catalog.build_gold(p);self.assertEqual(result['gold_status'],'draft');self.assertEqual(result['optimal_ids'],['A','B'])
            a=schema.read(Path(tmp)/'financial_product_agent/golden_set/catalog_answers.json')[0];self.assertEqual(a['expected']['excluded_ids'],['D']);self.assertEqual(a['expected']['relevance_grades']['A'],a['expected']['relevance_grades']['B'])
            with self.assertRaises(ValueError):catalog.build_gold(p)


class ReportTests(unittest.TestCase):
    case={'case_id':'T','question':'test','kind':'fixture','input':{},'expected':{},'gold_status':'approved'}
    config={'weights':{'a':90,'b':10},'pass_threshold':80,'must_pass':['mandatory']}
    def test_critical_overrides_score(self):
        r=classify(record(self.case,{},[check('x','a',True),check('critical','b',False,critical=True)]),self.config)
        self.assertEqual(r['score'],90);self.assertEqual(r['status'],'failed')
    def test_review_and_stale(self):
        r=classify(record(self.case,{},[check('x','a',True),check('pending','b')]),self.config);self.assertEqual(r['status'],'review_required')
        r=classify(record({**self.case,'gold_status':'draft'}, {}, [check('x','a',False)]),self.config);self.assertEqual(r['status'],'review_required')
        r=classify({**record(self.case,{},[check('x','a',True)],metrics={'recall@3':1}), 'eligible_for_aggregation':False},self.config)
        with tempfile.TemporaryDirectory() as tmp:
            meta={'agent':'test','mode':'live','planned_cases':1,'planned_official':1}
            s=report(Path(tmp),[r],meta,self.config)
            self.assertEqual(r['status'],'review_required');self.assertEqual(s['metrics'],{});self.assertIsNone(s['pass_rate_planned'])
    def test_outputs_and_errors(self):
        r=classify(record(self.case,{},[check('mandatory','a',False)],metrics={'accuracy':0}),self.config)
        with tempfile.TemporaryDirectory() as tmp:
            meta={'agent':'test','mode':'fixture','planned_cases':2,'planned_official':2}
            error={**record({**self.case,'case_id':'ERR'},None,[]),'status':'execution_error'}
            s=report(Path(tmp),[r,error],meta,self.config)
            self.assertEqual(s['graded_cases'],1);self.assertEqual(s['execution_coverage'],.5)
            for name in ('results','metrics','wrong_answers','execution_errors','metadata','review_required','not_run'):self.assertTrue((Path(tmp)/(name+'.json')).is_file())
            self.assertEqual(len(schema.read(Path(tmp)/'wrong_answers.json')),1);self.assertEqual(len(schema.read(Path(tmp)/'execution_errors.json')),1)
    def test_runner_all_and_case_failure(self):
        case={**self.case,'modes':['fixture']}
        def run(c,opts):
            if opts.mode!='fixture':raise AssertionError('mode')
            return record(c,{'answer':'test'},[check('ok','a',True)])
        with tempfile.TemporaryDirectory() as tmp,patch.object(runner,'ROOT',Path(tmp)),patch.object(runner,'select_cases',return_value=[case]),patch.object(runner,'load_metrics',return_value=self.config),patch.object(runner.importlib,'import_module',return_value=SimpleNamespace(run=run)),patch.object(runner,'commit',return_value='test'):
            sums=runner.execute(['supervisor','profile_agent'],Options())
            self.assertEqual(set(sums),{'supervisor','profile_agent'});self.assertTrue(all(s['status_counts']=={'passed':1} for s in sums.values()))
            self.assertEqual(len(list((Path(tmp)/'reports').glob('*/summary.json'))),1)
        with tempfile.TemporaryDirectory() as tmp,patch.object(runner,'ROOT',Path(tmp)),patch.object(runner,'select_cases',side_effect=ValueError('bad case')),patch.object(runner,'load_metrics',return_value=self.config):
            sums=runner.execute(['supervisor'],Options());self.assertEqual(sums['supervisor']['run_status'],'selection_error');self.assertEqual(len(list((Path(tmp)/'reports').glob('*/summary.json'))),1)
    def test_offline_network_guard(self):
        with patch.object(runner,'_OFFLINE',True):
            with self.assertRaises(PermissionError):socket.getaddrinfo('localhost',80)


if __name__=='__main__':unittest.main()
