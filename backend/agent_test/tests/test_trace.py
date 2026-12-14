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
            result_dir=next((Path(directory)/'supervisor/results').iterdir())
            rows=load_lines(result_dir)
            self.assertEqual([r['event'] for r in rows],['suite.start','case.start','agent.invoke','agent.invoke','case.end','suite.end'])
            self.assertEqual(rows[-2]['data']['status'],'passed')
            index=next((Path(directory)/'reports').glob('*/trace_index.md'))
            self.assertIn('supervisor/results/',index.read_text(encoding='utf-8'))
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
            rows=load_lines(next((Path(directory)/'supervisor/results').iterdir()))
            self.assertIn('case.unfinished',[r['event'] for r in rows]);self.assertEqual(rows[-1]['data']['status'],'interrupted')

if __name__=='__main__':unittest.main()
