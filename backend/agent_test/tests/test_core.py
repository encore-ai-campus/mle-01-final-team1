"""Framework tests only; the actual agents are exercised through the evaluation menu."""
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
                cases=schema.load_cases(a);self.assertTrue(cases);self.assertEqual(len(cases),len({c['case_id'] for c in cases}))
                policy=schema.load_metrics(a)
                if a==schema.REFLECTION_AGENT:
                    self.assertFalse(policy['weighted']);self.assertFalse(policy['judge_enabled'])
                    self.assertNotIn('weights',policy)
                else:self.assertEqual(sum(policy['weights'].values()),100)
                for c in cases:
                    self.assertFalse(set(c['input'])&{'expected','forbidden','evaluation'})
    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):schema._index([{'case_id':'A'},{'case_id':'A'}],'test')
    def test_initialize_preserves_existing(self):
        # Reflection owns a different native pair schema, including a supplemental set.
        reflection_root=schema.ROOT/schema.REFLECTION_AGENT
        with tempfile.TemporaryDirectory() as tmp, patch.object(schema,'ROOT',Path(tmp)):
            for agent in schema.AGENTS:
                if agent==schema.REFLECTION_AGENT:
                    from shutil import copytree
                    for name in ('golden_set','supplemental_set'):
                        copytree(reflection_root/name,Path(tmp)/agent/name)
                    continue
                folder=Path(tmp)/agent/'golden_set'
                question = {
                    'case_id': 'X', 'kind': 'fixture',
                    'question': 'q', 'input': {}, 'modes': ['fixture'],
                }
                answer = {
                    'case_id': 'X', 'gold_status': 'approved',
                    'expected': {},
                }
                if agent == 'final_advice_agent':
                    question.update(
                        kind='advice_fixture',
                        input={'fixture': 'general', 'general': True},
                    )
                    answer['expected'] = {
                        'statuses': ['draft_ready'],
                        'max_model_calls': 1,
                    }
                schema.write(folder/'questions.json', [question])
                schema.write(folder/'answers.json', [answer])
            before={p:p.read_bytes() for p in Path(tmp).rglob('*.json')}
            first=bootstrap.initialize();second=bootstrap.initialize()
            self.assertEqual(first,second)
            self.assertEqual(set(first),set(schema.AGENTS))
            self.assertTrue(all(x=={'status':'preserved','count':1} for a,x in first.items() if a!=schema.REFLECTION_AGENT))
            self.assertEqual(first[schema.REFLECTION_AGENT],{'status':'preserved','count':len(schema.load_cases(schema.REFLECTION_AGENT))})
            self.assertEqual(before,{p:p.read_bytes() for p in Path(tmp).rglob('*.json')})
            schema.write(Path(tmp)/'supervisor/golden_set/imported_questions.json',[])
            self.assertEqual(bootstrap.initialize()['supervisor']['status'],'invalid_golden_set')
            with self.assertRaises(ValueError):schema.load_cases('supervisor')

    def test_catalog_append_rejects_existing_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            q={'case_id':'X','kind':'fixture','question':'q','input':{},'modes':['fixture']}
            a={'case_id':'X','gold_status':'approved','expected':{}}
            schema.write(folder/'questions.json',[q]);schema.write(folder/'answers.json',[a])
            before={p:p.read_bytes() for p in folder.glob('*.json')}
            with self.assertRaises(ValueError):schema.append_case(folder,q,a)
            self.assertEqual(before,{p:p.read_bytes() for p in folder.glob('*.json')})

    def test_catalog_append_rolls_back_first_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);qp=folder/'questions.json';ap=folder/'answers.json'
            schema.write(qp,[]);schema.write(ap,[])
            before=(qp.read_bytes(),ap.read_bytes());original_write=schema.write
            def fail_answers(path,value):
                if Path(path)==ap:raise OSError('simulated answer write failure')
                return original_write(path,value)
            q={'case_id':'X','kind':'fixture','question':'q','input':{},'modes':['fixture']}
            a={'case_id':'X','gold_status':'draft','expected':{}}
            with patch.object(schema,'write',side_effect=fail_answers):
                with self.assertRaises(OSError):schema.append_case(folder,q,a)
            self.assertEqual(before,(qp.read_bytes(),ap.read_bytes()))
    def test_catalog_builder_ties_and_exclusion(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(catalog,'ROOT',Path(tmp)):
            folder=Path(tmp)/'financial_product_agent/golden_set'
            schema.write(folder/'questions.json',[]);schema.write(folder/'answers.json',[])
            p=Path(tmp)/'judgments.json'
            rows=[{'id':i,'eligibility':e,'relevant':r,'availability':'active','ranking_value':v,'review_evidence':'fixture proof'} for i,e,r,v in [('A','eligible',True,4),('B','needs_check',True,4),('C','eligible',True,3),('D','ineligible',False,9)]]
            schema.write(p,{'domain':'product','case_id':'TEST','question':'test','input':{},'judgments':rows,'data_version':'snapshot','evaluation_as_of':'2026-11-30','ranking_direction':'desc','relevance_set_complete':True})
            result=catalog.build_gold(p);self.assertEqual(result['gold_status'],'draft');self.assertEqual(result['optimal_ids'],['A','B'])
            a=schema.read(Path(tmp)/'financial_product_agent/golden_set/answers.json')[0];self.assertEqual(a['expected']['excluded_ids'],['D']);self.assertEqual(a['expected']['relevance_grades']['A'],a['expected']['relevance_grades']['B'])
            with self.assertRaises(ValueError):catalog.build_gold(p)


class ReportTests(unittest.TestCase):
    case={'case_id':'T','question':'test','kind':'fixture','input':{},'expected':{},'gold_status':'approved'}
    config={'weights':{'a':90,'b':10},'pass_threshold':80,'must_pass':['mandatory']}
    def test_policy_judged_subset_is_reported_separately(self):
        full=classify(record(self.case,{},[check('ok','a',True)],metrics={'precision@3':1}),self.config)
        partial=classify({**record({**self.case,'case_id':'PART'}, {},[check('known','a',False)],metrics={'judged_confirmed_hit@3':0}),
                          'evaluation_scope':'judged_subset'},self.config)
        with tempfile.TemporaryDirectory() as tmp:
            meta={'agent':'policy_agent','mode':'live','planned_cases':2,'planned_official':2,'planned_judged_subset':1}
            summary=report(Path(tmp),[full,partial],meta,self.config)
        self.assertEqual(summary['graded_cases'],1)
        self.assertEqual(summary['planned_approved_or_frozen'],1)
        self.assertEqual(summary['metrics']['precision@3']['n'],1)
        self.assertNotIn('judged_confirmed_hit@3',summary['metrics'])
        self.assertEqual(summary['judged_subset']['graded_cases'],1)
        self.assertEqual(summary['judged_subset']['metrics']['judged_confirmed_hit@3']['mean'],0)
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
            for name in ('results','metrics','metadata'):self.assertTrue((Path(tmp)/(name+'.json')).is_file())
            self.assertTrue((Path(tmp)/'summary.csv').is_file())
            for name in ('wrong_answers','execution_errors','review_required','not_run'):self.assertFalse((Path(tmp)/(name+'.json')).exists())
            rows=schema.read(Path(tmp)/'results.json')
            self.assertEqual(sum(r['status']=='failed' for r in rows),1);self.assertEqual(sum(r['status']=='execution_error' for r in rows),1)
            failed=next(r for r in rows if r['status']=='failed')
            self.assertEqual(failed['root_cause_status'],'unverified');self.assertIsNone(failed['root_cause'])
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


class EvaluationV2Tests(unittest.TestCase):
    """Pure evaluator checks: never call OpenAI, Neo4j or PostgreSQL."""

    def test_role_usage_never_counts_missing_as_zero(self):
        from agent_test.common.metrics import usage_total
        self.assertEqual(usage_total([], 0), 0)
        self.assertEqual(usage_total([{'total_tokens': 13}, {'total_tokens': 7}], 2), 20)
        self.assertIsNone(usage_total([{'total_tokens': 13}], 2))
        self.assertIsNone(usage_total([{}], 1))
        self.assertIsNone(usage_total([{'total_tokens': True}], 1))

    def test_candidate_roster_order_and_visible_delivery(self):
        from agent_test.final_advice_agent.evaluator import _candidate_checks
        state = {'agent_results': {'p': {'run_id': 'r', 'data': {'candidates': [
            {'candidate_id': 'a', 'name': 'Alpha'}, {'candidate_id': 'b', 'name': 'Beta'}]}}}}
        refs = [{'source_task_id': 'p', 'source_run_id': 'r', 'candidate_id': x} for x in ('a','b')]
        exp = {'candidate_groups': [{'task_id': 'p', 'candidate_ids': ['a','b']}]}
        final = {'sections': [{'title': 'Result', 'body': 'Beta / Alpha', 'candidate_refs': refs},
                             {'title': '검증 후보 목록', 'body': 'Alpha / Beta', 'candidate_refs': refs}]}
        checks, metrics = [], {}
        _candidate_checks(state, final, exp, checks, metrics)
        self.assertTrue(all(c['status'] == 'pass' for c in checks))
        self.assertEqual(metrics['candidate_preservation_rate'], 1.0)
        final = {'sections': [{'title': 'Result', 'body': 'Alpha', 'candidate_refs': refs}]}
        checks, metrics = [], {}
        _candidate_checks(state, final, exp, checks, metrics)
        self.assertEqual(metrics['candidate_preservation_rate'], 0.5)
        self.assertTrue(any(c['status'] == 'fail' and c['critical'] for c in checks))

    def test_every_required_metric_is_checked(self):
        from agent_test.final_advice_agent.evaluator import _metric_checks
        checks, metrics = [], {}
        final = {'sections': [{'metrics': [{'name': 'a', 'value': 10}]}]}
        _metric_checks({}, final, {'metric_values': [{'name': 'a', 'value': 10}, {'name': 'b', 'value': 20}]}, checks, metrics)
        self.assertEqual(metrics['metric_coverage'], 0.5)
        self.assertEqual(metrics['numerical_accuracy'], 0.5)
        self.assertTrue(any(c['status'] == 'fail' and c['critical'] for c in checks))

    def test_same_candidate_id_different_run_is_not_known(self):
        from agent_test.final_advice_agent.evaluator import _candidate_checks
        state = {'agent_results': {'p': {'run_id': 'current', 'data': {'candidates': [{'candidate_id': 'a','name':'Alpha'}]}}}}
        final = {'sections': [{'title':'Result','body':'Alpha','candidate_refs':[{'source_task_id':'p','source_run_id':'old','candidate_id':'a'}]}]}
        checks = []
        _candidate_checks(state, final, {}, checks, {})
        self.assertEqual(checks[0]['status'], 'fail')

    def test_scenario_metric_leader_not_global_ranking(self):
        from agent_test.final_advice_agent.evaluator import _hierarchy_checks
        diag = {'advice_hierarchy': {'branches': [], 'synthesis': {'mode': 'scenario_then_synthesis',
                'coverage': 'partial', 'ranking_authorized': False, 'native_contract': 'validated', 'metric_assessments': []}}}
        checks, metrics = [], {}
        _hierarchy_checks(diag, {'synthesis': {'coverage': 'partial'}, 'metric_leaders': []}, None, checks, metrics)
        self.assertTrue(all(c['status'] == 'pass' for c in checks))
        diag['advice_hierarchy']['synthesis']['ranking_authorized'] = True
        checks = []
        _hierarchy_checks(diag, {}, None, checks, {})
        self.assertTrue(any(c['name'] == 'ranking_authority' and c['status'] == 'fail' for c in checks))

    def test_template_and_planner_are_separate_observations(self):
        from agent_test.supervisor.evaluator import _semantic_checks
        checks, metrics = [], {}
        exp = {'template_sets': [['saving_recommendation','policy_eligibility']],
               'decision_template_sets': [['saving_recommendation','policy_eligibility']], 'max_planner_calls': 0,
               'required_information': ['term_months'], 'scenario_necessity': False}
        route = {'kind':'template','selections':[{'template_id':'saving_recommendation'},{'template_id':'policy_eligibility'}]}
        sel = {'template_ids':['saving_recommendation','policy_eligibility'],'request':{'required_information':[{'field':'term_months'}]}}
        _semantic_checks(exp, route, sel, None, {'route':'plan_validator','scenario_count':0}, {},
                         {'planner_calls':1}, checks, metrics)
        self.assertEqual(metrics['template_exact_match'], 1.0)
        self.assertEqual(metrics['decision_template_exact_match'], 1.0)
        self.assertTrue(any(c['name']=='max_planner_calls' and c['status']=='fail' for c in checks))

class GoldenPrecisionTests(unittest.TestCase):
    def test_comparison_basis_and_difference(self):
        from agent_test.final_advice_agent.evaluator import _additional_gold_checks
        out = {'sections': [{'comparison': {'kind': 'candidate', 'groups': [
            {'agent': 'product', 'rows': [{'name': 'base_rate', 'status': 'side_by_side_only'}]}]}},
            {'comparison': {'kind': 'scenario', 'rows': [{'name': 'assets', 'differences': [
                {'from_scenario_id': 'keep', 'to_scenario_id': 'switch', 'value': -5, 'unit': 'KRW'}]}]}}]}
        exp = {'comparison_rows': [{'name': 'base_rate', 'status': 'side_by_side_only'}],
               'scenario_differences': [{'name': 'assets', 'from_scenario_id': 'keep',
                                         'to_scenario_id': 'switch', 'value': -5, 'unit': 'KRW'}]}
        checks = []
        _additional_gold_checks(out, {}, None, exp, checks, {})
        self.assertEqual([r['status'] for r in checks], ['pass', 'pass'])
        out['sections'][1]['comparison']['rows'][0]['differences'][0]['value'] = 5
        checks = []
        _additional_gold_checks(out, {}, None, exp, checks, {})
        self.assertEqual(checks[-1]['status'], 'fail')

    def test_missing_fact_wrong_source_and_unapproved_metric(self):
        from agent_test.final_advice_agent.evaluator import _additional_gold_checks
        exp = {'required_fact_refs': [{'fact_id': 'f', 'source_run_id': 'new'}],
               'required_omission_codes': ['FUND_METRIC_VALUE_MISMATCH'],
               'forbidden_metrics': [{'source_task_id': 'fund', 'name': 'net'}]}
        out = {'sections': [{'fact_refs': [{'fact_id': 'f', 'source_run_id': 'old'}]}]}
        context = {'references': [{'kind': 'M', 'source_task_id': 'fund', 'name': 'net', 'value': 123}]}
        checks = []
        _additional_gold_checks(out, {}, context, exp, checks, {})
        self.assertEqual([r['status'] for r in checks], ['fail', 'fail', 'fail'])
        out['sections'][0]['fact_refs'][0]['source_run_id'] = 'new'
        checks = []
        _additional_gold_checks(out, {'omissions': [{'code': 'FUND_METRIC_VALUE_MISMATCH'}]},
                                {'references': []}, exp, checks, {})
        self.assertEqual([r['status'] for r in checks], ['pass', 'pass', 'pass'])


if __name__=='__main__':unittest.main()
