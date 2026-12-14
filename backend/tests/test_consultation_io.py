"""Offline coverage of the ordinary-consultation cloud bridge.

Fake SDK boundary only: never uses API keys, a cloud service, or financial DBs.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import json

import pytest

from agent.dev_evaluation import local_trace as tr
from services import consultation_io as io


class FakeSpan:
    def __init__(self, client, options):
        self.client = client
        self.name = options['name']
        parent = options.get('trace_context')
        self.parent = parent['parent_span_id'] if parent else None
        self.trace_id = parent['trace_id'] if parent else uuid4().hex
        self.id = uuid4().hex[:16]
        self.metadata = dict(options.get('metadata') or {})
        self.level = None
        self.closed = False

    def update(self, *, metadata, level=None):
        if self.client.fail_update:
            raise RuntimeError('PRIVATE_SDK_ERROR')
        self.metadata.update(metadata)
        self.level = level


class FakeClient:
    def __init__(self):
        self.spans = []
        self.fail_open = False
        self.fail_update = False
        self.fail_close = False

    @contextmanager
    def start_as_current_observation(self, **options):
        if self.fail_open:
            raise RuntimeError('PRIVATE_SDK_ERROR')
        span = FakeSpan(self, options)
        self.spans.append(span)
        try:
            yield span
        finally:
            span.closed = True
            if self.fail_close:
                raise RuntimeError('PRIVATE_SDK_ERROR')


@pytest.fixture
def client(monkeypatch, tmp_path):
    sdk = FakeClient()
    monkeypatch.setenv('APP_ENV', 'development')
    monkeypatch.setenv('CONSULTATION_TRACE_LEVEL', 'detail')
    monkeypatch.setenv('CONSULTATION_TRACE_CONSOLE', 'false')
    monkeypatch.setenv('LANGFUSE_ENABLED', 'true')
    monkeypatch.setattr(io, '_client', lambda: sdk)
    monkeypatch.setattr(tr, 'ROOT', tmp_path / 'logs')
    return sdk


def native(data):
    return json.loads(io.clean_io_attribute(json.dumps(data)))


def test_cloud_projection_is_structural_and_detail_is_local(client):
    value = {'status': 'completed', 'data': {'candidates': [{'name': 'PRIVATE PRODUCT', 'product_id': 'PRIVATE-ID', 'key_attributes': {'base_rate': 3.14159}}], 'search_meta': {'selected_count': 1}},
             'financial_profile': {'monthly_net_income_krw': 98765432}, 'question': 'PRIVATE QUESTION',
             'email': 'PRIVATE-EMAIL', 'unknown PRIVATE FIELD': 'PRIVATE SECRET'}
    out = native(io.project(value))
    text = json.dumps(out)
    for secret in ('PRIVATE', '98765432', '3.14159'):
        assert secret not in text
    assert out['fields']['$.status']['value'] == 'completed'
    assert out['fields']['$.data.candidates']['count'] == 1
    assert out['fields']['$.data.candidates[0].key_attributes.base_rate'] == {'type': 'number'}
    assert out['fields']['$.data.search_meta.selected_count']['value'] == 1


def test_forged_metadata_cannot_authorize_private_fields_or_values():
    p = io.project({'status': 'completed', 'question': 'secret'})
    p['fields'].append({'path': ['PRIVATE.monthly_net_income_krw'], 'kind': 'text', 'value': 'secret'})
    assert io.clean_io_attribute(json.dumps(p)) is None
    p = io.project({'status': 'completed', 'question': 'secret'})
    p['fields'][1]['value'] = 'PRIVATE STATUS'
    p['fields'][2]['value'] = 'PRIVATE QUESTION'
    assert 'PRIVATE' not in io.clean_io_attribute(json.dumps(p))
    assert io.clean_io_attribute('raw private input') is None
    assert io.clean_link_attribute(json.dumps('private id')) is None


def test_real_call_boundaries_one_trace_and_parallel_parents(client):
    def retrieve(request):
        return {'hits': [{'name': 'PRIVATE RESULT'}], 'status': 'completed'}
    wrapped = tr.trace_callable('search.retrieve', retrieve)
    calls = []

    def worker(state, config):
        agent = state['agent']
        calls.append(agent)
        out = wrapped({'query': 'PRIVATE SEARCH'})
        return {'agent_outbox': [{'status': 'completed', 'data': out}]}
    node = tr.wrap_node('task_runner', worker)

    def graph(state, config):
        with ThreadPoolExecutor(max_workers=2) as pool:
            fs = [pool.submit(node, {'agent': a, 'agent_input': {'task_id': a}}, config) for a in ('product', 'policy')]
            for f in fs:
                f.result()
        return {'phase': 'completed', 'workflow_report': {'status': 'completed'}}

    expected = {'status': 'completed', 'response': {'answer': 'PRIVATE ANSWER'}}
    @tr.trace_api
    def chat(body, owner):
        tr.run_graph(graph, {}, {}, source='invoke_consultation')
        return expected

    assert chat(SimpleNamespace(message='PRIVATE QUESTION'), 'PRIVATE OWNER') is expected
    assert sorted(calls) == ['policy', 'product']
    assert len({s.trace_id for s in client.spans}) == 1
    by_name = {s.name: s for s in client.spans if s.name != 'search.retrieve'}
    assert by_name['consultation.web'].parent is None
    assert by_name['consultation.graph'].parent == by_name['consultation.web'].id
    for name in ('agent.product', 'agent.policy'):
        assert by_name[name].parent == by_name['consultation.graph'].id
    assert {s.parent for s in client.spans if s.name == 'search.retrieve'} == {by_name['agent.product'].id, by_name['agent.policy'].id}
    assert all(s.closed for s in client.spans)
    assert all(s.metadata['local_trace_id'] == by_name['consultation.web'].metadata['local_trace_id'] for s in client.spans)
    assert 'PRIVATE' not in json.dumps([s.metadata for s in client.spans])
    assert len({s.metadata['local_span_id'] for s in client.spans}) == len(client.spans)
    files = list(Path(tr.ROOT).rglob('trace.jsonl'))
    assert len(files) == 1 and 'PRIVATE ANSWER' in files[0].read_text(encoding='utf-8')
    assert native(by_name['agent.product'].metadata['consultation_output'])['fields']['$.agent_outbox[0].status']['value'] == 'completed'


def test_supervisor_parallel_profile_memory_and_callback(client):
    @dataclass(frozen=True)
    class Ports:
        profile_agent: object
        retrieve_memory: object

    def sup(state, config):
        trace = tr.trace_for_config(config)
        ports = tr.trace_ports(Ports(lambda r: {'profile': {'financial_profile': {'monthly_net_income_krw': 82345678}}}, lambda r: {'retrieval_status': 'found', 'retrieved': [{'content': 'PRIVATE MEMORY'}]}), trace)
        with ThreadPoolExecutor(max_workers=2) as ex:
            f = ex.submit(ports.profile_agent, {'instruction': 'PRIVATE PROFILE'})
            m = ex.submit(ports.retrieve_memory, {'query': 'PRIVATE MEMORY QUERY'})
            assert f.result()['profile']['financial_profile']['monthly_net_income_krw'] == 82345678
            assert m.result()['retrieval_status'] == 'found'
        tr.supervisor_sink(trace)({'node': 'plan', 'output': {'decision': {'kind': 'submit_plan'}}})
        return {'phase': 'completed'}
    node = tr.wrap_node('supervisor', sup)
    tr.run_graph(lambda s,c: node(s,c), {}, {}, source='graph_cli')
    spans = {s.name: s for s in client.spans}
    assert spans['profile.prepare'].parent == spans['agent.supervisor'].id
    assert spans['memory.retrieve'].parent == spans['agent.supervisor'].id
    assert spans['supervisor.step.plan'].parent == spans['agent.supervisor'].id
    assert 'consultation_input' not in spans['supervisor.step.plan'].metadata
    assert 'PRIVATE' not in json.dumps([s.metadata for s in client.spans])
    assert native(spans['memory.retrieve'].metadata['consultation_output'])['fields']['$.retrieved']['count'] == 1


@pytest.mark.parametrize('key,value', [('APP_ENV','production'), ('LANGFUSE_ENABLED','false')])
def test_flags_disable_cloud(client, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    expected = {'phase':'completed'}
    assert tr.run_graph(lambda s,c: expected, {}, {}, source='graph_cli') is expected
    assert not client.spans


def test_existing_environment_only_is_sufficient(client, monkeypatch):
    monkeypatch.delenv('CONSULTATION_TRACE_LEVEL', raising=False)
    monkeypatch.delenv('CONSULTATION_TRACE_CONSOLE', raising=False)
    monkeypatch.delenv('LANGFUSE_CONSULTATION_IO_ENABLED', raising=False)
    result = {'phase': 'completed'}
    assert tr.run_graph(lambda s,c: result, {}, {}, source='graph_cli') is result
    assert client.spans[0].name == 'consultation.graph'
    files = list(tr.ROOT.rglob('trace.jsonl'))
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding='utf-8').splitlines()[0])['level'] == 'summary'


def test_cloud_only_when_local_file_logging_is_off(client, monkeypatch):
    monkeypatch.setenv('CONSULTATION_TRACE_LEVEL', 'off')
    expected = {'phase':'completed'}
    assert tr.run_graph(lambda s,c: expected, {}, {}, source='graph_cli') is expected
    assert [span.name for span in client.spans] == ['consultation.graph']
    assert client.spans[0].closed
    assert not tr.ROOT.exists()
    assert not tr._RUNS


def test_both_sinks_disabled_preserve_exact_config(client, monkeypatch):
    monkeypatch.setenv('CONSULTATION_TRACE_LEVEL', 'off')
    monkeypatch.setenv('LANGFUSE_ENABLED', 'false')
    original = {'configurable': {'existing': True}}
    result = tr.run_graph(lambda s,c: c, {}, original, source='graph_cli')
    assert result is original
    assert not client.spans and not tr.ROOT.exists()
    assert not tr._RUNS


def test_disk_failure_does_not_disable_cloud(client, monkeypatch):
    def fail_open(*args, **kwargs):
        raise OSError('PRIVATE PATH')
    monkeypatch.setattr(tr.Trace, '_open', fail_open)
    expected = {'phase': 'completed'}
    assert tr.run_graph(lambda s,c: expected, {}, {}, source='graph_cli') is expected
    assert len(client.spans) == 1 and client.spans[0].closed
    assert not list(tr.ROOT.rglob('trace.jsonl'))
    assert not tr._RUNS


def test_test_source_does_not_create_cloud_span(client):
    tr.run_graph(lambda s,c: {'phase':'completed'}, {}, {}, source='test')
    assert not client.spans


def test_sdk_failures_do_not_change_original_result_or_exception(client):
    expected = {'phase': 'completed'}
    client.fail_open = True
    assert tr.run_graph(lambda s,c: expected, {}, {}, source='graph_cli') is expected
    client.fail_open = False
    client.fail_update = True
    client.fail_close = True
    assert tr.run_graph(lambda s,c: expected, {}, {}, source='graph_cli') is expected
    original = ValueError('PRIVATE BUSINESS ERROR')
    def bad(s,c):
        raise original
    with pytest.raises(ValueError) as caught:
        tr.run_graph(bad, {}, {}, source='graph_cli')
    assert caught.value is original
    assert all(s.closed for s in client.spans)
    assert not tr._RUNS


def test_handled_error_and_exception_are_marked_without_message(client):
    tr.run_graph(lambda s,c: {'phase':'failed'}, {}, {}, source='graph_cli')
    assert client.spans[0].level == 'ERROR'
    def bad(s,c):
        raise ValueError('PRIVATE BUSINESS ERROR')
    with pytest.raises(ValueError):
        tr.run_graph(bad, {}, {}, source='graph_cli')
    assert client.spans[-1].level == 'ERROR'
    assert 'PRIVATE' not in json.dumps(client.spans[-1].metadata)


def test_projection_and_span_bounds(client, monkeypatch):
    p = io.project({'data': [{'candidates': [{'status': 'completed'}] * 4000}] * 4000})
    assert len(p['fields']) <= io.MAX_ROWS and p['truncated']
    assert len(json.dumps(p, separators=(',', ':'))) <= io.MAX_BYTES
    monkeypatch.setattr(io, 'MAX_SPANS', 2)
    def graph(s,c):
        f = tr.trace_callable('search.retrieve', lambda x: {'status':'completed'})
        for i in range(8):
            f({'id': i})
        return {'phase':'completed'}
    tr.run_graph(graph, {}, {}, source='graph_cli')
    assert len(client.spans) == 2 and all(s.closed for s in client.spans)
    assert native(client.spans[0].metadata['consultation_output'])['dropped_spans'] == 7


def test_real_export_mask_maps_only_safe_custom_io():
    # In the full backend, use the locked Langfuse SDK's real patch classes.
    pytest.importorskip('langfuse.types')
    from services.observability import _mask_otel_spans
    attrs = {io.INPUT_ATTR: json.dumps('PRIVATE RAW INPUT'), io.OUTPUT_ATTR: json.dumps('PRIVATE RAW OUTPUT'),
             io.INPUT_META: json.dumps(io.project({'question':'PRIVATE QUESTION'})),
             io.OUTPUT_META: json.dumps(io.project({'status':'completed','response':{'answer':'PRIVATE ANSWER'}})),
             io.LINK_META: json.dumps('trace_'+'a'*32), 'gen_ai.usage.input_tokens': 42,
             'langfuse.observation.model.name':'test-model', 'private.attribute':'PRIVATE SECRET'}
    patch = _mask_otel_spans(params=SimpleNamespace(spans={'a': SimpleNamespace(attributes=attrs)})).span_patches['a']
    actual = {k:v for k,v in attrs.items() if k not in patch.delete_attributes}
    actual.update(patch.set_attributes)
    assert 'PRIVATE' not in json.dumps(actual)
    assert json.loads(actual[io.OUTPUT_ATTR])['fields']['$.status']['value'] == 'completed'
    assert actual['gen_ai.usage.input_tokens'] == 42
    assert actual['langfuse.observation.model.name'] == 'test-model'
    assert io.INPUT_META not in actual and io.OUTPUT_META not in actual
    # No custom metadata: ordinary callback raw inputs/outputs still removed.
    raw = {io.INPUT_ATTR:'"PRIVATE"',io.OUTPUT_ATTR:'"PRIVATE"'}
    patch = _mask_otel_spans(params=SimpleNamespace(spans={'b': SimpleNamespace(attributes=raw)})).span_patches['b']
    assert set(patch.delete_attributes) == set(raw) and not patch.set_attributes


def test_real_langgraph_parallel_config_propagation(client):
    pytest.importorskip('langgraph')
    from typing import TypedDict, Annotated, Literal
    from operator import add
    from langchain_core.runnables import RunnableConfig
    from langgraph.graph import StateGraph, START, END
    from langgraph.types import Send, Command

    class State(TypedDict, total=False):
        phase: str
        agent_outbox: Annotated[list[dict], add]

    def supervisor(state, config):
        return Command(update={'phase':'executing'}, goto=[Send('task_runner', {'agent': a, 'agent_input': {'task_id': a}}) for a in ('product','fund')])
    supervisor.__annotations__ = {'state': State, 'config': RunnableConfig, 'return': Command[Literal['task_runner']]}

    def worker(state, config):
        return {'agent_outbox': [{'status':'completed', 'data':{'calculations': []}}]}
    worker.__annotations__ = {'state':dict, 'config':RunnableConfig}
    graph = StateGraph(State)
    graph.add_node('supervisor', tr.wrap_node('supervisor', supervisor))
    graph.add_node('task_runner', tr.wrap_node('task_runner', worker))
    graph.add_edge(START, 'supervisor')
    graph.add_edge('task_runner', END)
    compiled = graph.compile()
    result = tr.run_graph(lambda s,c: compiled.invoke(s, config=c), {'phase':'planning','agent_outbox':[]}, {}, source='graph_cli')
    assert len(result['agent_outbox']) == 2
    spans = {s.name:s for s in client.spans}
    assert {'consultation.graph','agent.supervisor','agent.product','agent.fund'} <= set(spans)
    assert {spans[n].parent for n in ('agent.supervisor','agent.product','agent.fund')} == {spans['consultation.graph'].id}
    assert len({s.trace_id for s in client.spans}) == 1
