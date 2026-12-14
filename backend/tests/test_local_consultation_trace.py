"""Offline regression coverage of local trace boundaries, not a live DB/LLM test."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent.dev_evaluation import local_trace as tr


@dataclass(frozen=True)
class Ports:
    profile_agent: object = None
    get_profile_fields: object = None
    retrieve_memory: object = None


class LocalTraceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'logs'
        root_patch = patch.object(tr, 'ROOT', self.root)
        root_patch.start(); self.addCleanup(root_patch.stop)
        env_patch = patch.dict(os.environ, {'APP_ENV': 'development', 'CONSULTATION_TRACE_LEVEL': 'detail', 'CONSULTATION_TRACE_CONSOLE': 'false'})
        env_patch.start(); self.addCleanup(env_patch.stop)

    def traces(self):
        return sorted(self.root.rglob('trace.jsonl'))

    def events(self, path=None):
        paths = self.traces()
        if path is None:
            self.assertEqual(len(paths), 1)
            path = paths[0]
        rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        self.assertEqual([r['seq'] for r in rows], list(range(1, len(rows)+1)))
        self.assertTrue(all(r['schema_version'] == tr.SCHEMA for r in rows))
        self.assertEqual(rows[-1]['event'], 'trace.finish')
        self.assertEqual(len({r['trace_id'] for r in rows}), 1)
        self.assertTrue(path.with_name('trace.md').is_file())
        return rows

    def test_production_is_off_even_with_detail(self):
        state = {'messages': []}
        cfg = {'configurable': {'keep': object()}}
        out = object()
        def invoke(s, c):
            self.assertIs(s, state); self.assertIs(c, cfg)
            return out
        with patch.dict(os.environ, {'APP_ENV': 'production'}):
            self.assertIs(tr.run_graph(invoke, state, cfg, source='test'), out)
            self.assertIs(tr.trace_api(lambda body, current_user: out)(object(), object()), out)
        self.assertFalse(self.root.exists())

    def test_explicit_off_and_unknown_level(self):
        for choice in ('off', 'invalid'):
            with patch.dict(os.environ, {'CONSULTATION_TRACE_LEVEL': choice}):
                self.assertEqual(tr.run_graph(lambda s, c: s, {'x': 1}, {}, source='test'), {'x': 1})
        self.assertFalse(self.root.exists())

    def test_api_graph_single_trace_original_return_and_config(self):
        cfg = {'configurable': {'existing': object()}}
        out = {'status': 'completed', 'response': {'answer': 'synthetic answer'}}
        state = {'phase': 'planning', 'messages': [{'role': 'user', 'content': 'synthetic question'}]}
        calls = []
        def worker(s, config):
            calls.append('graph')
            self.assertIs(s, state)
            self.assertIs(config['configurable']['existing'], cfg['configurable']['existing'])
            self.assertIsNotNone(tr.trace_for_config(config))
            return {'phase': 'completed'}
        @tr.trace_api
        def api(body, current_user, *, observation=None):
            self.assertEqual(current_user, 'private-authenticated-user')
            tr.run_graph(worker, state, cfg, source='invoke_consultation')
            return out
        self.assertIs(api(SimpleNamespace(message='synthetic question'), 'private-authenticated-user'), out)
        self.assertEqual(calls, ['graph'])
        self.assertNotIn(tr.CONFIG_KEY, cfg['configurable'])
        rows = self.events()
        self.assertEqual([(r['event'], r['phase']) for r in rows], [('api.chat', 'input'), ('graph.invoke', 'input'), ('graph.invoke', 'return'), ('api.chat', 'return'), ('trace.finish', 'event')])
        self.assertEqual(rows[1]['parent_span_id'], rows[0]['span_id'])
        self.assertNotIn('private-authenticated-user', self.traces()[0].read_text(encoding='utf-8'))
        self.assertIsNone(tr.trace_for_config())
        self.assertFalse(tr._RUNS)

    def test_actual_search_boundaries_and_parallel_task_spans(self):
        outputs = []
        def retrieve(request):
            outputs.append(request['id'])
            return {'hits': [{'source_id': request['id'], 'name': 'synthetic'}]}
        observed = tr.trace_callable('search.retrieve', retrieve)
        def task(state, config):
            req = state['agent_input']
            result = observed({'id': req['task_id']})
            return {'agent_outbox': [{'task_id': req['task_id'], 'status': 'completed', 'data': result}]}
        node = tr.wrap_node('task_runner', task)
        def graph(state, config):
            inputs = [{'agent': 'product', 'agent_input': {'task_id': cid, 'run_id': 'run-'+cid, 'plan_revision': 1}} for cid in ('A', 'B')]
            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(lambda x: node(x, config), inputs))
            self.assertEqual(len(results), 2)
            return {'phase': 'completed'}
        tr.run_graph(graph, {}, {}, source='graph_cli')
        rows = self.events()
        self.assertCountEqual(outputs, ['A','B'])
        starts = {r['span_id']: r for r in rows if r['phase']=='input'}
        graph_span = next(r['span_id'] for r in rows if r['event']=='graph.invoke' and r['phase']=='input')
        for r in rows:
            if r['event']=='node.task_runner' and r['phase']=='input': self.assertEqual(r['parent_span_id'], graph_span)
            if r['event']=='search.retrieve':
                self.assertEqual(starts[r['parent_span_id']]['event'], 'node.task_runner')
                self.assertEqual(starts[r['parent_span_id']]['task']['task_id'], r['task']['task_id'])
            if r['phase']=='return': self.assertIn(r['span_id'], starts)
        self.assertEqual(len([r for r in rows if r['event']=='search.retrieve' and r['phase']=='return']), 2)

    def test_supervisor_ports_in_worker_thread(self):
        raw = Ports(profile_agent=lambda r: {'profile': {'financial_profile': {'monthly_net_income_krw': 2800000}}},
                    get_profile_fields=lambda fields: {'field_status': dict.fromkeys(fields, 'available')},
                    retrieve_memory=lambda r: {'retrieval_status': 'found', 'retrieved': [{'memory_id': 'M1', 'content':'synthetic prior advice'}]})
        def supervisor(state, config):
            trace = tr.trace_for_config(config)
            ports = tr.trace_ports(raw, trace)
            sink = tr.supervisor_sink(trace)
            with ThreadPoolExecutor(max_workers=2) as ex:
                p = ex.submit(ports.profile_agent, {'instruction':'read income'})
                m = ex.submit(ports.retrieve_memory, {'query':'previous savings'})
                self.assertEqual(p.result()['profile']['financial_profile']['monthly_net_income_krw'], 2800000)
                self.assertEqual(m.result()['retrieval_status'], 'found')
            sink({'node':'plan', 'output': {'decision': {'kind':'submit_plan'}}})
            return {'phase':'completed'}
        node = tr.wrap_node('supervisor', supervisor)
        tr.run_graph(lambda s,c: node(s,c), {}, {}, source='test')
        rows = self.events()
        span = next(r['span_id'] for r in rows if r['event']=='node.supervisor' and r['phase']=='input')
        for r in rows:
            if r['event'].startswith('port.') or r['event']=='supervisor.step': self.assertEqual(r['parent_span_id'], span)
        self.assertEqual(len([r for r in rows if r['event'].startswith('port.') and r['phase']=='return']), 2)
        self.assertIn('synthetic prior advice', self.traces()[0].read_text(encoding='utf-8'))
        self.assertEqual(raw.profile_agent({'instruction':'still original'})['profile']['financial_profile']['monthly_net_income_krw'],2800000)

    def test_actual_existing_acceptance_state_delta(self):
        state = {'phase': 'executing', 'review_results': {}}
        update = {'phase': 'composing', 'review_results': {'task-1': {'acceptance': {'status': 'passed', 'issues': []}}},
                  'workflow_report': {'stages': [{'stage': 'collector', 'status': 'completed'}]}}
        node = tr.wrap_node('collector', lambda s, config: update)
        result = tr.run_graph(lambda s,c: node(s,c), state, {}, source='test')
        self.assertIs(result, update)
        self.assertEqual(state, {'phase': 'executing', 'review_results': {}})
        rows = self.events()
        row = next(r for r in rows if r['event']=='node.collector' and r['phase']=='return')
        self.assertEqual(row['data']['delta']['reviews']['task-1']['acceptance'], 'passed')
        self.assertEqual(row['data']['delta']['phase'], 'executing→composing')
        self.assertEqual(row['result_status'], 'completed')

    def test_summary_omits_private_values_but_preserves_status_and_field_names(self):
        with patch.dict(os.environ, {'CONSULTATION_TRACE_LEVEL': 'summary'}):
            state = {'messages':[{'role':'user','content':'Very private request 8234111'}], 'financial_profile':{'monthly_net_income_krw':8234111}, 'consultation_id':'consultation_private_123'}
            def invoke(s,c):
                port = tr.trace_ports(Ports(get_profile_fields=lambda fields: {'field_status':{'financial_profile.monthly_net_income_krw':'available'}}))
                port.get_profile_fields(['financial_profile.monthly_net_income_krw'])
                return {'phase':'completed'}
            tr.run_graph(invoke, state, {}, source='test')
        rows = self.events()
        raw = self.traces()[0].read_text(encoding='utf-8')
        for secret in ('Very private request', '8234111', 'consultation_private_123'):
            self.assertNotIn(secret, raw)
        self.assertIn('monthly_net_income_krw', raw)
        self.assertIn('available', raw)
        self.assertEqual(rows[-1]['data']['status'], 'completed')

    def test_detail_redacts_sensitive_keys_and_token_patterns(self):
        raw = {'question':'email alice@example.com; Bearer abcdef12345678; sk-test12345678901234; 010-1234-5678',
               'financial_profile': {'monthly_net_income_krw': 2800000, 'account_number': 'ACCTPRIVATE'},
               'password':'PWDPRIVATE','access_token':'TOKENPRIVATE','birth_date':'2000-01-01','prompt':'PROMPTPRIVATE',
               'url':'postgresql://user:password@private-host/db', 'embedding':[1,2,3]}
        projected, flags = tr._project(raw, 'detail')
        text = json.dumps(projected, ensure_ascii=False)
        for secret in ('alice@example.com','abcdef12345678','sk-test12345678901234','010-1234-5678','ACCTPRIVATE','PWDPRIVATE','TOKENPRIVATE','2000-01-01','PROMPTPRIVATE','private-host'):
            self.assertNotIn(secret,text)
        self.assertIn('2800000',text)
        self.assertTrue(flags['redacted'])

    def test_original_error_preserved_without_error_text(self):
        error = RuntimeError('raw password=secret-private')
        def fail(s,c): raise error
        with self.assertRaises(RuntimeError) as ctx:
            tr.run_graph(fail, {}, {}, source='test')
        self.assertIs(ctx.exception, error)
        rows = self.events()
        self.assertTrue(any(r['phase']=='error' and r['data']['error_type']=='RuntimeError' for r in rows))
        self.assertEqual(rows[-1]['data']['status'],'failed')
        self.assertNotIn('secret-private', self.traces()[0].read_text(encoding='utf-8'))
        self.assertFalse(tr._RUNS)

    def test_bounded_events_reserve_terminal_record(self):
        with patch.object(tr,'MAX_EVENTS',5):
            def invoke(s,c):
                fn = tr.trace_callable('search.plan', lambda domain, question: {'status':'completed'})
                for _ in range(20):fn('product','sample')
                return {'phase':'completed'}
            tr.run_graph(invoke,{}, {},source='test')
        rows=self.events()
        self.assertEqual(len(rows),5)
        self.assertGreater(rows[-1]['data']['dropped_events'],0)

    def test_overlarge_event_keeps_valid_json_and_truncation_flag(self):
        with patch.object(tr,'MAX_EVENT_BYTES',256):
            tr.run_graph(lambda s,c: {'phase':'completed','workflow_report':{'response':{'answer':'X'*10000}}}, {}, {}, source='test')
        rows=self.events()
        self.assertTrue(any(r['truncated'] for r in rows))

    def test_creation_failure_is_fail_open(self):
        answer={'phase':'completed'}
        with patch.object(tr.Trace,'_open',side_effect=OSError('private path')):
            self.assertIs(tr.run_graph(lambda s,c:answer,{}, {},source='test'),answer)
        self.assertFalse(tr._RUNS)

    def test_event_failure_is_fail_open(self):
        answer={'phase':'completed'}
        with patch.object(tr,'_project',side_effect=ValueError('private output')):
            self.assertIs(tr.run_graph(lambda s,c:answer,{}, {},source='test'),answer)
        self.assertFalse(tr._RUNS)

    def test_concurrent_requests_remain_isolated(self):
        @tr.trace_api
        def api(body, user):
            return {'status':'completed','response':{'answer':body.message}}
        with ThreadPoolExecutor(max_workers=2) as ex:
            list(ex.map(lambda q: api(SimpleNamespace(message=q),'private'), ('case-one-unique', 'case-two-unique')))
        paths=self.traces(); self.assertEqual(len(paths),2)
        for p in paths:
            self.events(p)
            text=p.read_text()
            self.assertNotEqual('case-one-unique' in text, 'case-two-unique' in text)
        self.assertFalse(tr._RUNS)


if __name__ == '__main__':
    unittest.main()
