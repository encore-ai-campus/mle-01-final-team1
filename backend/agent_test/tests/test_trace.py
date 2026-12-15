from __future__ import annotations
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from types import SimpleNamespace
import unittest

from agent_test.common.trace import TraceWriter, current_trace, payload, MAX_EVENT_CHARS
from agent_test.common import runner
from agent_test.common.metrics import check
from agent_test.common.report import record
from agent_test.common.options import Options


def load_lines(out):
    return [json.loads(line) for line in (Path(out)/'trace.jsonl').read_text(encoding='utf-8').splitlines()]


class TraceTests(unittest.TestCase):
    def writer(self, directory, level='detail'):
        return TraceWriter(directory,agent='supervisor',run_id='test',mode='fixture',level=level)

    def test_call_boundary_and_pairing(self):
        with TemporaryDirectory() as directory:
            writer=self.writer(directory)
            obj={'amount':500000}; seen=[]
            def fn(arg):seen.append(arg);return {'status':'completed','value':arg['amount']}
            with writer.bind('C-01') as log:
                self.assertIs(current_trace(),log)
                self.assertEqual(log.call('profile.read',fn,obj,input_data=obj),{'status':'completed','value':500000})
            writer.finish();rows=load_lines(directory)
            self.assertEqual(len(seen),1);self.assertIs(seen[0],obj)
            self.assertEqual([r['phase'] for r in rows],['input','return'])
            self.assertEqual(rows[0]['span_id'],rows[1]['span_id'])
            self.assertEqual(rows[0]['data'],obj);self.assertEqual(rows[1]['data']['value'],500000)
            self.assertEqual(rows[1]['case_id'],'C-01');self.assertIsNotNone(rows[1]['duration_ms'])
            self.assertEqual(writer.info()['status'],'complete')
            self.assertIsNone(current_trace().writer)

    def test_failure_keeps_completed_events_and_original_exception(self):
        with TemporaryDirectory() as directory:
            writer=self.writer(directory)
            def bad():raise ValueError('do not export sensitive exception text')
            with writer.bind('C') as log:
                with self.assertRaisesRegex(ValueError,'sensitive exception'):log.call('call',bad,input_data={})
            rows=load_lines(directory)
            self.assertEqual([r['phase'] for r in rows],['input','error'])
            self.assertEqual(rows[1]['data'],{'error_type':'ValueError'})
            self.assertNotIn('sensitive exception',(Path(directory)/'trace.md').read_text(encoding='utf-8'))

    def test_concurrent_callbacks_keep_case_id_and_sequence(self):
        with TemporaryDirectory() as directory:
            writer=self.writer(directory)
            with writer.bind('THREAD') as log:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(lambda n:log.call('read',lambda x:{'n':x},n,input_data={'n':n}),range(12)))
            rows=load_lines(directory)
            self.assertEqual(len(rows),24)
            self.assertEqual([r['seq'] for r in rows],list(range(1,25)))
            self.assertEqual({r['case_id'] for r in rows},{'THREAD'})
            for span in {r['span_id'] for r in rows}:
                self.assertEqual([r['phase'] for r in rows if r['span_id']==span],['input','return'])

    def test_redaction_and_bounds(self):
        secret='sk-example123456789012345'
        cleaned,flags=payload({'nested':{'OPENAI_API_KEY':secret,'access_token':'secret-token','input_tokens':10},'message':'Bearer secret-value '+secret,'rows':['a'*4000]*100,'embedding':[.1,.2]})
        raw=json.dumps(cleaned,ensure_ascii=False,separators=(',',':'))
        self.assertTrue(flags['redacted']);self.assertTrue(flags['truncated'])
        self.assertNotIn(secret,raw);self.assertNotIn('secret-token',raw);self.assertNotIn('secret-value',raw)
        self.assertIn('input_tokens',raw);self.assertLessEqual(len(raw),MAX_EVENT_CHARS)

    def test_summary_and_off(self):
        for level in ('summary','off'):
            with self.subTest(level=level),TemporaryDirectory() as directory:
                writer=self.writer(directory,level)
                with writer.bind('C') as log:self.assertEqual(log.call('read',lambda:{'value':123},input_data={'input':456}),{'value':123})
                writer.finish()
                if level=='off':self.assertFalse((Path(directory)/'trace.jsonl').exists());self.assertEqual(writer.info()['status'],'disabled')
                else:
                    rows=load_lines(directory);self.assertEqual(len(rows),2)
                    self.assertTrue(all(r['data'] is None and r['payload_status']=='omitted_by_level' for r in rows))

    def test_trace_io_failure_does_not_change_agent_call(self):
        with TemporaryDirectory() as directory:
            writer=self.writer(directory)
            with writer.bind('C') as log,patch.object(Path,'open',side_effect=OSError('disk failed')):
                result=log.call('test',lambda:42,input_data={'n':1})
            self.assertEqual(result,42);self.assertEqual(writer.info()['status'],'error')
            self.assertEqual(writer.info()['error_type'],'OSError')

    def test_returned_record_source_and_markdown_fence(self):
        with TemporaryDirectory() as directory:
            writer=self.writer(directory)
            with writer.bind('C') as log:log.emit('fund.calculation','process',source='returned_record',data={'note':'```\n# not a heading','value':100})
            row=load_lines(directory)[0]
            self.assertEqual(row['source'],'returned_record');self.assertIsNone(row['duration_ms'])
            self.assertIn('````json',(Path(directory)/'trace.md').read_text(encoding='utf-8'))

    def test_runner_keeps_grading_and_links(self):
        case={'case_id':'T','question':'test','input':{},'expected':{},'gold_status':'approved','kind':'test','modes':['fixture']}
        config={'weights':{'a':100},'pass_threshold':80}
        def run(c,opts):
            result=current_trace().call('agent.invoke',lambda:{'value':2},input_data={'x':1})
            return record(c,result,[check('ok','a',True)])
        with TemporaryDirectory() as directory,patch.object(runner,'ROOT',Path(directory)),patch.object(runner,'select_cases',return_value=[case]),patch.object(runner,'load_metrics',return_value=config),patch.object(runner.importlib,'import_module',return_value=SimpleNamespace(run=run)),patch.object(runner,'commit',return_value='test'):
            summary=runner.execute(['supervisor'],Options())['supervisor']
            self.assertEqual(summary['status_counts'],{'passed':1})
            self.assertEqual(summary['trace']['status'],'complete')
            result_dir=next((Path(directory)/'reports').glob('supervisor_fixture_*/supervisor'))
            self.assertFalse((Path(directory)/'supervisor/results').exists())
            rows=load_lines(result_dir)
            self.assertEqual([r['event'] for r in rows],['suite.start','case.start','agent.invoke','agent.invoke','case.end','suite.end'])
            self.assertEqual(rows[-2]['data']['status'],'passed')
            index=next((Path(directory)/'reports').glob('*/summary.md'))
            self.assertIn('(supervisor/trace.md)',index.read_text(encoding='utf-8'))
            self.assertIn('(supervisor/results.json)',index.read_text(encoding='utf-8'))
            self.assertEqual(index.parent,result_dir.parent)
            self.assertEqual(summary['trace']['event_count'],len(rows))
            off=runner.execute(['supervisor'],Options(trace_level='off'))['supervisor']
            self.assertEqual(off['mean_score_measured_only'],summary['mean_score_measured_only'])
            self.assertEqual(off['status_counts'],summary['status_counts'])
            self.assertEqual(off['trace']['status'],'disabled')

    def test_interrupt_records_unfinished(self):
        case={'case_id':'T','question':'test','input':{},'expected':{},'gold_status':'approved','kind':'test','modes':['fixture']}
        config={'weights':{'a':100},'pass_threshold':80}
        def run(c,opts):raise KeyboardInterrupt()
        with TemporaryDirectory() as directory,patch.object(runner,'ROOT',Path(directory)),patch.object(runner,'select_cases',return_value=[case]),patch.object(runner,'load_metrics',return_value=config),patch.object(runner.importlib,'import_module',return_value=SimpleNamespace(run=run)),patch.object(runner,'commit',return_value='test'):
            summary=runner.execute(['supervisor'],Options())['supervisor']
            self.assertEqual(summary['run_status'],'interrupted')
            rows=load_lines(next((Path(directory)/'reports').glob('supervisor_fixture_*/supervisor')))
            self.assertIn('case.unfinished',[r['event'] for r in rows]);self.assertEqual(rows[-1]['data']['status'],'interrupted')

class CentralReportTests(unittest.TestCase):
    def test_multi_run_and_disabled_trace_overview(self):
        case={'case_id':'T','question':'test','input':{},'expected':{},'gold_status':'approved','kind':'test','modes':['fixture']}
        config={'weights':{'a':100},'pass_threshold':80}
        def run(c,opts):return record(c,{},[check('ok','a',True)])
        with TemporaryDirectory() as directory,patch.object(runner,'ROOT',Path(directory)),patch.object(runner,'select_cases',return_value=[case]),patch.object(runner,'load_metrics',return_value=config),patch.object(runner.importlib,'import_module',return_value=SimpleNamespace(run=run)),patch.object(runner,'commit',return_value='test'):
            root=Path(directory)
            result=runner.execute(['supervisor','profile_agent'],Options(trace_level='off'))
            folder=next((root/'reports').glob('multi_fixture_*'))
            self.assertTrue((folder/'summary.json').is_file())
            index=(folder/'summary.md').read_text(encoding='utf-8')
            for agent in result:
                for name in ('metrics.json','results.json','summary.csv','metadata.json'):
                    self.assertTrue((folder/agent/name).is_file())
                for name in ('wrong_answers.json','review_required.json','execution_errors.json','not_run.json'):
                    self.assertFalse((folder/agent/name).exists())
                self.assertIn(f'({agent}/results.json)',index)
                self.assertIn(f'({agent}/metrics.json)',index)
                self.assertFalse((folder/agent/'trace.md').exists())
                self.assertNotIn(f'({agent}/trace.md)',index)
                self.assertFalse((root/agent/'results').exists())
            second=runner.execute(['supervisor'],Options(trace_level='off'))
            self.assertEqual(second['supervisor']['status_counts'],{'passed':1})
            self.assertEqual(len(list((root/'reports').glob('*/summary.json'))),2)

    def test_history_lookup_and_failed_only_and_compare(self):
        from agent_test.common.schema import write
        agent='supervisor'
        older='20261214T010000_000000Z_aabbcc'
        newer='20261215T020000_000000Z_abcdef'
        other='20261216T020000_000000Z_123abc'
        meta={'agent':agent,'mode':'fixture','gold_hash':'g','metrics_hash':'m','data_version_attestation':None,'judge_enabled':False,'judge_model':None,'evaluation_contract':'agent_eval.v2','trace_level':'detail'}
        def seed(path,rid,*,mode='fixture',failed=False,value=0):
            write(path/'metadata.json',{**meta,'run_id':rid,'mode':mode})
            write(path/'results.json',[{'case_id':'X','status':'failed' if failed else 'passed'}])
            write(path/'metrics.json',{'metrics':{'accuracy':{'mean':value,'n':1}}})
        with TemporaryDirectory() as directory,patch.object(runner,'ROOT',Path(directory)):
            root=Path(directory)
            old=root/agent/'results'/older
            new=root/'reports'/f'{agent}_fixture_{newer}'/agent
            seed(old,older,value=.5)
            seed(new,newer,failed=True,value=.75)
            seed(root/agent/'results'/newer,newer,value=0)  # duplicate, ignored
            seed(root/'reports'/f'{agent}_live_{other}'/agent,other,mode='live')
            malformed=root/'reports'/'bad'/agent/'metadata.json';malformed.parent.mkdir(parents=True);malformed.write_text('{',encoding='utf-8')
            self.assertEqual([p for p,_ in runner.previous(agent,'fixture')],[new,old])
            self.assertEqual(len(list(runner.previous(agent,'live'))),1)
            with patch.object(runner,'load_cases',return_value=[{'case_id':i,'modes':['fixture'],'gold_status':'approved'} for i in ('X','Y')]):
                self.assertEqual([c['case_id'] for c in runner.select_cases(agent,'fixture',failed_only=True)],['X'])
            compared=runner.compare(agent,'fixture')
            self.assertTrue(compared['comparable'])
            self.assertEqual(compared['metric_deltas']['accuracy']['delta'],.25)

    def test_selection_error_keeps_central_report(self):
        config={'weights':{'a':100},'pass_threshold':80}
        with TemporaryDirectory() as directory,patch.object(runner,'ROOT',Path(directory)),patch.object(runner,'select_cases',side_effect=ValueError('test')),patch.object(runner,'load_metrics',return_value=config),patch.object(runner,'commit',return_value='test'):
            result=runner.execute(['supervisor'],Options(trace_level='off'))
            folder=next((Path(directory)/'reports').glob('supervisor_fixture_*'))
            self.assertEqual(result['supervisor']['run_status'],'selection_error')
            self.assertTrue((folder/'summary.json').is_file())
            self.assertIn('(supervisor/results.json)',(folder/'summary.md').read_text(encoding='utf-8'))
            self.assertTrue((folder/'supervisor'/'metadata.json').is_file())

    def test_compact_overview_keeps_draft_failures_and_unknown_usage(self):
        cases=[{'case_id':i,'question':'synthetic secret input','input':{},'expected':{},'gold_status':status,'kind':'test','modes':['fixture']} for i,status in [('BAD','approved'),('DRAFT','draft'),('ERR','approved'),('SKIP','approved')]]
        config={'weights':{'a':100},'pass_threshold':80}
        def run(c,opts):
            if c['case_id']=='ERR':raise ValueError('private error body')
            if c['case_id']=='SKIP':raise runner.NotSupported('fixture not available')
            return record(c,{'answer':'synthetic secret output'},[check('failed_contract','a',False)],metrics={'accuracy':0},observations={'decision_calls':1} if c['case_id']=='BAD' else {})
        with TemporaryDirectory() as directory,patch.object(runner,'ROOT',Path(directory)),patch.object(runner,'select_cases',return_value=cases),patch.object(runner,'load_metrics',return_value=config),patch.object(runner.importlib,'import_module',return_value=SimpleNamespace(run=run)),patch.object(runner,'commit',return_value='test'):
            result=runner.execute(['supervisor'],Options(trace_level='off'))['supervisor']
            folder=next((Path(directory)/'reports').glob('supervisor_fixture_*'))
            text=(folder/'summary.md').read_text(encoding='utf-8')
            rows=json.loads((folder/'supervisor'/'results.json').read_text(encoding='utf-8'))
            self.assertEqual(result['status_counts'],{'failed':1,'review_required':1,'execution_error':1,'not_supported':1})
            self.assertEqual(set(r['case_id'] for r in rows),{'BAD','DRAFT','ERR','SKIP'})
            for cid in ('BAD','DRAFT','ERR','SKIP'):self.assertIn('| '+cid+' |',text)
            self.assertIn('failed&#95;contract',text);self.assertIn('ValueError',text);self.assertIn('미측정',text)
            self.assertIn('진단용 관측 KPI',text)
            self.assertNotIn('synthetic secret',text);self.assertNotIn('private error body',text)
            self.assertFalse((folder/'trace_index.md').exists())
            self.assertEqual(rows[0]['root_cause_status'],'unverified')
            for name in ('wrong_answers','review_required','execution_errors','not_run'):self.assertFalse((folder/'supervisor'/(name+'.json')).exists())

if __name__=='__main__':unittest.main()
