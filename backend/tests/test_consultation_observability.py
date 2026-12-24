"""Local unit tests plus real-LangGraph integration when its dependency is installed."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import inspect
import json
from threading import Barrier, Event
from typing import Annotated, TypedDict
from operator import add

import pytest
from fastapi import HTTPException

import agent.graph.observability as obs
from api.consultation_stream import ProgressBuffer, stream_chat
from services.state_observability import clean_trace_attribute


def test_parallel_agents_and_no_raw_payload(monkeypatch):
    public = []
    run = obs.ObservationRun(public.append)
    run.enable_trace(True)
    monkeypatch.setattr(obs, '_current_run', lambda: run)
    barrier = Barrier(2)

    @obs.observe_node('task_runner')
    def task_runner(state):
        barrier.wait(timeout=3)
        return {'agent_outbox': [{'status': state['result_status'], 'data': {'income': 5000000}}]}

    def state(agent, status, char):
        return {'agent': agent, 'result_status': status, 'agent_input': {
            'run_id': 'run_' + char * 32, 'task_id': 'private task name ' + char,
            'scenario_id': 'private scenario', 'user_query': 'private query', 'plan_revision': 2}}

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(task_runner, state('product', 'completed', 'a'))
        b = pool.submit(task_runner, state('policy', 'failed', 'b'))
        assert a.result()['agent_outbox'][0]['status'] == 'completed'
        assert b.result()['agent_outbox'][0]['status'] == 'failed'
    assert [p['event'] for p in public[:2]] == ['agent.started', 'agent.started']
    assert {p['event'] for p in public[2:]} == {'agent.completed', 'agent.failed'}
    assert [p['sequence'] for p in public] == [1, 2, 3, 4]
    assert len({p['execution_id'] for p in public}) == 2
    assert len({p['scenario_ref'] for p in public}) == 1
    assert len({p['task_ref'] for p in public}) == 2
    combined = json.dumps([public, run.drain_trace()])
    assert 'private' not in combined and '5000000' not in combined


def test_state_update_and_reducer_diff_redacted():
    run = obs.ObservationRun()
    run.enable_trace(True)
    state = {'phase': 'planning', 'financial_profile': {'income': 1234567}, 'agent_outbox': []}
    run.observe_boundary('supervisor', state)
    state['financial_profile']['income'] = 7654321
    run.observe_write('supervisor', {'phase': 'executing', 'financial_profile': state['financial_profile']})
    run.observe_boundary('task_runner', {'agent': 'product', 'agent_input': {'secret': 'private'}})
    run.observe_write('task_runner', {'agent_outbox': [{'data': 'private'}]}, {'execution_id': 'run_' + 'c' * 32})
    run.observe_boundary('collector', {**state, 'phase': 'executing', 'agent_outbox': [{'data': 'private'}]})
    events = run.drain_trace()
    assert [e['event'] for e in events] == ['state.initial', 'state.update', 'state.update', 'state.merged']
    assert events[2]['execution_id'] == 'run_' + 'c' * 32
    merged = events[-1]
    assert merged['step'] == 1 and merged['sources'] == ['supervisor', 'task_runner']
    assert merged['observed_at'] == 'collector'
    diff = {d['field']: d for d in merged['changes']}
    # Same shape means the field was written, but value equality is unknown.
    assert diff['financial_profile']['action'] == 'unknown'
    assert diff['financial_profile']['before'] == diff['financial_profile']['after'] == {'kind': 'mapping', 'size': 1}
    assert diff['phase']['before']['phase'] == 'planning'
    assert diff['phase']['after']['phase'] == 'executing'
    raw = json.dumps(events)
    assert '1234567' not in raw and '7654321' not in raw and 'private' not in raw


def test_mask_allowlist_rebuilds_attributes():
    run = obs.ObservationRun()
    run.enable_trace(True)
    run.emit('state.merged', step=1, sources=['collector', 'private'], changes=[
        {'field': 'phase', 'action': 'changed', 'before': {'kind': 'text', 'phase': 'planning', 'value': 'secret'},
         'after': {'kind': 'text', 'phase': 'unknown private text'}},
        {'field': 'arbitrary private field', 'action': 'changed', 'before': {'kind': 'text'}, 'after': {'kind': 'text'}},
    ], raw_state='secret')
    row = run.drain_trace()[0]
    row['raw_state'] = 'secret'
    row['changes'][0]['before']['raw'] = 'secret'
    clean = clean_trace_attribute(json.dumps([row]))
    assert clean is not None and 'secret' not in clean and 'private' not in clean
    assert json.loads(clean)[0]['sources'] == ['collector']
    assert clean_trace_attribute('private') is None
    assert clean_trace_attribute(json.dumps([{'event': 'arbitrary'}])) is None


def test_observer_preserves_signature_and_exception(monkeypatch):
    events = []
    run = obs.ObservationRun(events.append)
    monkeypatch.setattr(obs, '_current_run', lambda: run)

    def fn(state: dict, config: dict) -> dict:
        raise RuntimeError('do not expose exception text')

    wrapped = obs.observe_node('supervisor')(fn)
    assert inspect.signature(wrapped) == inspect.signature(fn)
    with pytest.raises(RuntimeError):
        wrapped({}, {})
    assert [e['event'] for e in events] == ['agent.started', 'agent.failed']
    assert 'exception text' not in json.dumps(events)


def test_nonthrowing_sink(monkeypatch):
    def fail(_):
        raise RuntimeError('sink failure')
    run = obs.ObservationRun(fail)
    monkeypatch.setattr(obs, '_current_run', lambda: run)
    sentinel = {'workflow_report': {'stages': [{'stage': 'supervisor', 'status': 'completed'}]}}
    assert obs.observe_node('supervisor')(lambda state: sentinel)({}) is sentinel


def test_observed_graph_keeps_original_invoke_and_result(monkeypatch):
    from contextlib import contextmanager
    exported = []
    @contextmanager
    def fake_scope(enabled):
        yield object()
    monkeypatch.setattr(obs, 'trace_scope', fake_scope)
    monkeypatch.setattr(obs, 'enqueue_trace', lambda target, events: exported.extend(events))
    expected = {'phase': 'completed'}
    class Graph:
        calls = 0
        def stream(self, *args, **kwargs):
            raise AssertionError('must not substitute stream for invoke')
        def invoke(self, state, *, config):
            self.calls += 1
            assert config['configurable']['budget'] == 'existing budget'
            run = config['configurable'][obs.CONFIG_KEY]
            run.observe_boundary('entry', state)
            run.observe_write('collector', {'phase': 'completed'})
            assert not exported
            return expected
    graph = Graph()
    result = obs.invoke_observed(graph, {'phase': 'planning'}, config={'configurable': {'budget': 'existing budget'}}, trace_enabled=True)
    assert graph.calls == 1 and result is expected
    assert [e['event'] for e in exported] == ['state.initial', 'state.update', 'state.merged']
    assert exported[-1]['observed_at'] == 'final_output'


def test_disabled_trace_preserves_invoke_path():
    class Graph:
        def invoke(self, state, *, config):
            return state, config
    graph = Graph()
    config = {'configurable': {'existing': True}}
    state = {'phase': 'planning'}
    assert obs.invoke_observed(graph, state, config=config) == (state, config)
    run = obs.ObservationRun()
    result = obs.invoke_observed(graph, state, config=config, observation=run)
    assert result[1]['configurable'][obs.CONFIG_KEY] is run
    assert obs.CONFIG_KEY not in config['configurable']


def test_buffer_bound_and_close():
    buffer = ProgressBuffer(limit=2)
    for i in range(3):
        buffer.push({'sequence': i})
    assert buffer.drain() == ([{'sequence': 1}, {'sequence': 2}], 1)
    buffer.close()
    buffer.push({'sequence': 9})
    assert buffer.drain() == ([], 0)


def parse_frame(frame):
    if not isinstance(frame, str):
        frame = frame.decode()
    lines = frame.splitlines()
    return lines[0][7:], json.loads(lines[1][6:])


def test_sse_progress_before_chat_completion():
    proceed = Event()
    called = []
    def chat(body, user, *, observation):
        called.append((body, user))
        observation.run_event('running')
        observation.emit('agent.started', public=True, status='running', node='supervisor', agent='supervisor', execution_id='exec_' + 'd' * 32)
        assert proceed.wait(timeout=4)
        observation.emit('agent.completed', public=True, status='completed', node='supervisor', agent='supervisor', execution_id='exec_' + 'd' * 32)
        return {'status': 'completed', 'response': {'answer': 'same envelope'}}
    async def exercise():
        response = stream_chat('body', 'owner', chat)
        assert response.media_type == 'text/event-stream'
        iterator = response.body_iterator
        start = parse_frame(await anext(iterator))
        agent = parse_frame(await asyncio.wait_for(anext(iterator), timeout=3))
        assert start[1]['event'] == 'run.started' and agent[1]['event'] == 'agent.started'
        proceed.set()
        rest = [parse_frame(item) async for item in iterator]
        assert [item[0] for item in rest] == ['progress', 'progress', 'result']
        assert rest[-2][1]['event'] == 'run.completed'
        assert rest[-1][1]['response']['answer'] == 'same envelope'
        assert len(called) == 1
    try:
        asyncio.run(exercise())
    finally:
        proceed.set()


@pytest.mark.parametrize('status,event', [('partial','run.completed'), ('waiting_for_user','run.waiting_for_input'), ('failed','run.failed')])
def test_sse_terminal_status(status, event):
    def chat(body, user, *, observation):
        observation.run_event('running')
        return {'status': status}
    async def exercise():
        rows = [parse_frame(item) async for item in stream_chat({}, {}, chat).body_iterator]
        assert rows[-2][1]['event'] == event
        assert rows[-1] == ('result', {'status': status})
    asyncio.run(exercise())


def test_sse_existing_http_error_and_no_replay():
    called = []
    def chat(body, user, *, observation):
        called.append(user)
        observation.run_event('running')
        raise HTTPException(409, 'existing conflict')
    async def exercise():
        rows = [parse_frame(item) async for item in stream_chat({}, 'owner', chat).body_iterator]
        assert rows[-2][1]['event'] == 'run.failed'
        assert rows[-1] == ('error', {'http_status': 409, 'detail': 'existing conflict'})
        assert called == ['owner']
    asyncio.run(exercise())


def test_real_langgraph_command_and_parallel_reducer(monkeypatch):
    pytest.importorskip('langgraph')
    from langgraph.graph import StateGraph, START, END
    from langgraph.types import Command, Send
    from langchain_core.runnables import RunnableConfig
    from contextlib import contextmanager
    from typing import Literal

    class State(TypedDict, total=False):
        phase: str
        agent_outbox: Annotated[list[dict], add]

    # Avoid future-annotation forward refs to function-local type definitions.
    def supervisor(state, config):
        return Command(update={'phase': 'executing'}, goto=[Send('task_runner', {'agent': a, 'agent_input': {
            'task_id': a, 'scenario_id': 'same', 'run_id': 'run_' + c * 32}}) for a, c in [('product', 'a'), ('policy', 'b')]])
    supervisor.__annotations__ = {'state': State, 'config': RunnableConfig, 'return': Command[Literal['task_runner']]}
    def task_runner(state, config):
        assert isinstance(config['configurable'][obs.CONFIG_KEY], obs.ObservationRun)
        return {'agent_outbox': [{'status': 'completed', 'run_id': state['agent_input']['run_id']}]}
    task_runner.__annotations__ = {'state': dict, 'config': RunnableConfig}
    graph = StateGraph(State)
    graph.add_node('supervisor', obs.observe_node('supervisor')(supervisor))
    graph.add_node('task_runner', obs.observe_node('task_runner')(task_runner))
    graph.add_edge(START, 'supervisor')
    graph.add_edge('task_runner', END)
    compiled = graph.compile()
    @contextmanager
    def fake_scope(enabled):
        yield object()
    exported = []
    monkeypatch.setattr(obs, 'trace_scope', fake_scope)
    monkeypatch.setattr(obs, 'enqueue_trace', lambda target, events: exported.extend(events))
    public = []
    result = obs.invoke_observed(compiled, {'phase': 'planning', 'agent_outbox': []}, config={},
                                 observation=obs.ObservationRun(public.append), trace_enabled=True)
    assert len(result['agent_outbox']) == 2
    assert {p['agent'] for p in public if p['event'] == 'agent.started'} == {'product','policy','supervisor'}
    merged = [e for e in exported if e['event'] == 'state.merged'][-1]
    assert any(d['field'] == 'agent_outbox' and d['after'].get('size') == 2 for d in merged['changes'])


def test_safe_plan_counts_and_unknown_fields():
    run = obs.ObservationRun()
    run.enable_trace(True)
    run.observe_boundary('dispatcher', {'execution_plan': {'revision': 1, 'tasks': [
        {'status': 'pending', 'objective': 'private'}]}, 'scenario_state': {'scenarios': [{'name': 'private'}]}})
    run.observe_write('collector', {'execution_plan': {}})
    run.observe_boundary('evidence', {'execution_plan': {'revision': 1, 'tasks': [
        {'status': 'completed', 'objective': 'private'}]}, 'scenario_state': {'scenarios': [{'name': 'private'}]}})
    rows = run.drain_trace()
    diff = rows[-1]['changes'][0]
    assert diff['field'] == 'execution_plan'
    assert diff['before']['status_counts'] == {'pending': 1}
    assert diff['after']['status_counts'] == {'completed': 1}
    assert 'private' not in json.dumps(rows)


def test_profile_port_is_actual_call_only_and_request_local(monkeypatch):
    from dataclasses import dataclass
    public = []
    run = obs.ObservationRun(public.append)
    monkeypatch.setattr(obs, '_current_run', lambda: run)
    original = lambda payload: {'profile': payload}
    @dataclass(frozen=True)
    class Ports:
        profile_agent: object
    ports = Ports(original)
    observed = obs.observe_profile_port(ports)
    assert observed is not ports and ports.profile_agent is original
    assert public == []
    assert observed.profile_agent({'income': 123456789}) == {'profile': {'income': 123456789}}
    assert [e['agent'] for e in public] == ['profile', 'profile']
    assert [e['node'] for e in public] == ['supervisor.profile_agent'] * 2
    assert '123456789' not in json.dumps(public)
    assert obs.observe_profile_port(Ports(None)).profile_agent is None


def test_repeat_and_handled_supervisor_failure(monkeypatch):
    public = []
    run = obs.ObservationRun(public.append)
    monkeypatch.setattr(obs, '_current_run', lambda: run)
    @obs.observe_node('supervisor')
    def supervisor(state):
        return {'workflow_report': {'stages': [{'stage': 'supervisor', 'status': state['status']}]}}
    supervisor({'status': 'failed'})
    supervisor({'status': 'completed'})
    assert [e['event'] for e in public] == ['agent.started','agent.failed','agent.started','agent.completed']
    assert public[0]['execution_id'] == public[1]['execution_id']
    assert public[2]['execution_id'] == public[3]['execution_id']
    assert public[0]['execution_id'] != public[2]['execution_id']


def test_no_deep_walk_or_serialization_for_large_nested_state():
    class NoSerialize:
        def model_dump(self, *args, **kwargs):
            raise AssertionError('nested serialization not allowed')
        def __deepcopy__(self, memo):
            raise AssertionError('nested copying not allowed')
        def __repr__(self):
            raise AssertionError('raw repr not allowed')
    huge = {'private': [NoSerialize()] * 100000, 'text': 'private' * 1000000}
    run = obs.ObservationRun()
    run.enable_trace(True)
    run.observe_boundary('entry', {'agent_results': {'x': {'status': 'completed', 'data': huge}}, 'financial_profile': huge})
    run.observe_write('collector', {'agent_results': {'x': {'status': 'completed', 'data': huge}}})
    run.observe_boundary('renderer', {'agent_results': {'x': {'status': 'completed', 'data': huge}}, 'financial_profile': huge})
    events = run.drain_trace()
    assert [e['event'] for e in events] == ['state.initial', 'state.update', 'state.merged']
    assert len(json.dumps(events)) < 3000
    assert 'private' not in json.dumps(events)


def test_export_queue_is_bounded_and_does_not_wait_for_slow_sdk():
    from services.state_observability import TraceExporter
    started, release = Event(), Event()
    calls = []
    def slow(target, events):
        calls.append(events)
        started.set()
        assert release.wait(5)
    worker = TraceExporter(limit=1, export=slow)
    try:
        assert worker.submit('target', ['first'])
        assert started.wait(2)
        assert worker.submit('target', ['second'])
        assert not worker.submit('target', ['overflow'])
        assert calls == [['first']]
    finally:
        release.set()
        worker._queue.join()
    assert calls == [['first'], ['second']]


def test_export_batches_are_masked_and_linked_to_same_trace():
    from contextlib import contextmanager
    from services.state_observability import export_events, MAX_BATCH_EVENTS
    run = obs.ObservationRun()
    run.enable_trace(True)
    for _ in range(40):
        run.emit('state.update', step=0, node='entry', fields=['messages', 'private'])
    events = run.drain_trace()
    for event in events:
        event['raw'] = 'private'
    batches = []
    trace = {'trace_id': 'a' * 32, 'parent_span_id': 'b' * 16}
    class Client:
        @contextmanager
        def start_as_current_observation(self, **kwargs):
            assert kwargs == {'name': 'state.timeline', 'as_type': 'span', 'trace_context': trace}
            class Span:
                def update(self, *, metadata):
                    rows = metadata['state_event']
                    assert 1 <= len(rows) <= MAX_BATCH_EVENTS
                    assert clean_trace_attribute(json.dumps(rows)) is not None
                    assert 'private' not in json.dumps(rows)
                    batches.extend(rows)
            yield Span()
    export_events((Client(), trace), events)
    assert len(batches) == len(events) == 40
    assert [e['sequence'] for e in batches] == list(range(1, 41))


def test_failed_trace_scope_still_invokes_once(monkeypatch):
    from contextlib import contextmanager
    @contextmanager
    def no_sdk(enabled):
        yield None
    monkeypatch.setattr(obs, 'trace_scope', no_sdk)
    calls = []
    class Graph:
        def invoke(self, state, *, config):
            calls.append(state)
            assert config['configurable'][obs.CONFIG_KEY]._trace_enabled is False
            return state
    state = {'phase': 'planning'}
    assert obs.invoke_observed(Graph(), state, config={}, trace_enabled=True) is state
    assert calls == [state]


def test_graph_exception_not_replaced_or_retried(monkeypatch):
    from contextlib import contextmanager
    @contextmanager
    def scope(enabled):
        yield object()
    monkeypatch.setattr(obs, 'trace_scope', scope)
    def broken_export(*args):
        raise RuntimeError('export failed')
    monkeypatch.setattr(obs, 'enqueue_trace', broken_export)
    class Graph:
        calls = 0
        def invoke(self, state, *, config):
            self.calls += 1
            raise ValueError('original graph error')
    graph = Graph()
    with pytest.raises(ValueError, match='original graph error'):
        obs.invoke_observed(graph, {}, config={}, trace_enabled=True)
    assert graph.calls == 1


def test_actual_main_workflow_matches_observed_path(monkeypatch):
    """Use the existing production-graph fixture, actual Fund/validation/renderer.
    This test needs the repository's locked dependencies and source, not credentials.
    """
    pytest.importorskip('langgraph')
    from contextlib import contextmanager
    from pathlib import Path
    import importlib.util
    fixture = Path(__file__).with_name('test_consultation_workflow.py')
    if not fixture.exists():
        pytest.skip('requires the actual main checkout')
    spec = importlib.util.spec_from_file_location('main_workflow_fixture', fixture)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from agent.supervisor.runtime import make_input
    @contextmanager
    def scope(enabled):
        yield object()
    captured = []
    monkeypatch.setattr(obs, 'trace_scope', scope)
    monkeypatch.setattr(obs, 'enqueue_trace', lambda target, events: captured.extend(events))
    decision = m.decision(m.task())
    state = make_input(None, '매월 십만원을 일년 저축하면 원금은 얼마인가요?')
    baseline = m.build(decision).invoke(state, config={'recursion_limit': 128})
    progress = []
    observed = obs.invoke_observed(m.build(decision), state, config={'recursion_limit': 128},
                                   observation=obs.ObservationRun(progress.append), trace_enabled=True)
    assert baseline['phase'] == observed['phase'] == 'completed'
    assert baseline['workflow_report']['status'] == observed['workflow_report']['status'] == 'completed'
    assert observed['final_advice']['validation'] == baseline['final_advice']['validation'] == 'passed'
    assert baseline['workflow_report']['stages'] == observed['workflow_report']['stages']
    assert baseline['workflow_report']['planned_waves'] == observed['workflow_report']['planned_waves']
    assert [t['status'] for t in baseline['execution_plan']['tasks']] == [t['status'] for t in observed['execution_plan']['tasks']]
    assert {e['agent'] for e in progress if e['event'] == 'agent.started'} >= {'supervisor', 'fund', 'final_advice'}
    assert any(e.get('observed_at') == 'collector' for e in captured)
    assert any(e.get('observed_at') == 'final_output' for e in captured)
