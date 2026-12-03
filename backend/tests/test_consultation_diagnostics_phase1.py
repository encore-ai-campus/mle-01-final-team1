"""Development export regression without connecting to Neo4j.

Load the real collector and summary code. Only the network lookup module is
stubbed, in a temporary module scope. No application modules are replaced.
"""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / 'agent' / 'tests' / 'dev_evaluation'


class DiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pkg=ModuleType('_phase1_dev_fixture');pkg.__path__=[str(ROOT)]
        lookup=ModuleType('_phase1_dev_fixture.neo4j_lookup')
        lookup.add_ref=lambda *a:None;lookup.lookup=lambda ids:[];lookup.parse_ref=lambda ref:None
        cls.context=patch.dict(sys.modules,{pkg.__name__:pkg,lookup.__name__:lookup})
        cls.context.start()
        def load(name):
            full=pkg.__name__+'.'+name
            spec=importlib.util.spec_from_file_location(full,ROOT/(name+'.py'))
            mod=importlib.util.module_from_spec(spec);sys.modules[full]=mod;spec.loader.exec_module(mod);return mod
        try:
            cls.collector=load('collector');cls.summary=load('summary_sheet');cls.exporter=load('excel_exporter')
        except BaseException:
            cls.context.stop();raise

    @classmethod
    def tearDownClass(cls):cls.context.stop()

    def test_previous_candidates_not_counted_or_shown(self):
        candidates=[{'run_state':'CURRENT','source_id':'a','selected':'YES','retrieved':'YES'},
                    {'run_state':'SUPERSEDED_OR_UNACCEPTED','source_id':'b','selected':'YES','retrieved':'YES'}]
        summary=self.summary.trace_summary(candidates)
        self.assertIn('검색 1건',summary);self.assertIn('이전/미채택 1건',summary)
        self.assertEqual([x['source_id'] for x,_ in self.summary.candidate_display(candidates)],['a'])

    def test_failure_reason_in_summary(self):
        t={'task_id':'fund','agent':'fund','scenario_id':None,'status':'failed','run_id':'r','depends_on':[]}
        out={'task_id':'fund','scenario_id':None,'status':'failed','run_id':'r','plan_revision':1,'warnings':['AGENT_ERROR:ValueError','secret input 12345'],'needed_fields':[],'data':{}}
        state={'execution_plan':{'revision':1,'tasks':[t]},'agent_results':{'fund':out},'workflow_report':{'status':'failed','tasks':{'fund':{'reason':'agent_execution_failed'}}}}
        table=self.collector.build_tables({},state,{},lookup_fn=lambda ids:[])
        meta=table['01_상담기록'][0]
        summary=self.summary.diagnostic_summary(meta)
        self.assertIn('fund: failed',summary);self.assertIn('AGENT_ERROR:ValueError',summary)
        self.assertNotIn('secret input',summary)
        self.assertIn('execution_diagnostics',self.exporter.ordered_headers('01_상담기록',[meta]))
        self.assertTrue(any(r[0]=='실패/추가 확인 원인' for r in self.summary.summary_rows(table)))

    def test_formula_escape(self):
        self.assertEqual(self.exporter.cell_value('=1+1'),"'=1+1")

if __name__=='__main__':unittest.main()
