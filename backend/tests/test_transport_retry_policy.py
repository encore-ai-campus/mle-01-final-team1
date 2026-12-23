"""Offline fault injection; real request budget, no external calls or keys."""
from __future__ import annotations

import errno
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
import json
import socket
import ssl
from urllib.error import HTTPError, URLError

import pytest

from agent.graph.execution_policy import ExecutionBudget, budget_scope, model_open, task_scope
from agent.graph.transport_retry import RetryAllowance, run_transport


def _http(code, headers=None, body=None):
    return HTTPError('https://example.invalid/private', code, 'private error',
                     headers or {}, BytesIO(body) if body is not None else None)


def _action(*outcomes):
    calls = []
    remaining = iter(outcomes)

    def invoke():
        calls.append(1)
        result = next(remaining)
        if isinstance(result, Exception):
            raise result
        return result
    return invoke, calls


def _no_sleep(_):
    pass


@pytest.mark.parametrize('error', [
    _http(408), _http(429), _http(500), _http(502), _http(503), _http(504),
    ConnectionResetError(), URLError(ConnectionAbortedError()),
    URLError(socket.gaierror(socket.EAI_AGAIN, 'temporary')),
])
def test_transient_failure_recovers(error):
    action, calls = _action(error, {'validated_later': True})
    assert run_transport(action, role='decision', sleep=_no_sleep) == {'validated_later': True}
    assert len(calls) == 2


@pytest.mark.parametrize('error', [
    _http(400), _http(401), _http(403), _http(404), _http(501),
    _http(429, {'Retry-After': '60'}), _http(503, {'x-should-retry': 'false'}),
    _http(429, body=b'{"error":{"code":"insufficient_quota"}}'),
    TimeoutError(), URLError(TimeoutError()), URLError(ssl.SSLError('tls')),
    URLError(socket.gaierror(socket.EAI_NONAME, 'unknown')),
    OSError(errno.EACCES, 'denied'), OSError('unknown'), ValueError('bad JSON'),
])
def test_permanent_or_expensive_error_is_not_retried(error):
    action, calls = _action(error, {'unexpected': True})
    with pytest.raises(type(error)) as info:
        run_transport(action, role='fund', sleep=_no_sleep)
    assert info.value is error
    assert len(calls) == 1


def test_provider_delay_is_respected():
    action, calls = _action(_http(429, {'Retry-After': '1.25'}), 'ok')
    delays = []
    assert run_transport(action, role='policy_selector', sleep=delays.append) == 'ok'
    assert delays == [1.25] and len(calls) == 2


def test_transport_allowance_shared_across_semantic_stages():
    allowance = RetryAllowance()
    action, calls = _action(_http(503), 'repairable bad response', _http(503), 'never')
    assert run_transport(action, role='product_selector', allowance=allowance,
                         sleep=_no_sleep) == 'repairable bad response'
    with pytest.raises(HTTPError):
        run_transport(action, role='product_selector', allowance=allowance, sleep=_no_sleep)
    assert len(calls) == 3


def test_retry_only_once_and_keep_final_exception():
    final = _http(502)
    action, calls = _action(_http(503), final, 'never')
    with pytest.raises(HTTPError) as info:
        run_transport(action, role='fund', sleep=_no_sleep)
    assert info.value is final and len(calls) == 2


def _budgeted_action(role, outcomes):
    action, calls = _action(*outcomes)

    @contextmanager
    def opener(request, *, timeout):
        yield BytesIO(json.dumps(action()).encode())

    def call():
        with model_open(object(), timeout=15, role=role, opener=opener) as response:
            return json.load(response)
    return call, calls


def test_real_budget_counts_both_http_attempts_and_sanitizes_diagnostics():
    budget = ExecutionBudget(seconds=60, max_calls=5, terminal_seconds=15, terminal_calls=1)
    action, calls = _budgeted_action('fund', [_http(503), {'ok': True}])
    with budget_scope(budget), task_scope(budget, 'fund_run'):
        assert run_transport(action, role='fund', sleep=_no_sleep) == {'ok': True}
    report = budget.report()
    assert len(calls) == report['llm_calls'] == 2
    assert report['task_costs']['fund_run']['llm_calls'] == 2
    assert [e['status'] for e in report['events']] == ['failed', 'completed']
    assert [e['code'] for e in report['diagnostics']] == [
        'TRANSPORT_RETRY_STARTED', 'TRANSPORT_RETRY_RESPONSE']
    assert 'private' not in json.dumps(report)


def test_retry_does_not_consume_terminal_reserve():
    budget = ExecutionBudget(seconds=60, max_calls=2, terminal_calls=1)
    error = _http(503)
    action, calls = _budgeted_action('decision', [error, 'never'])
    with budget_scope(budget):
        with pytest.raises(HTTPError) as info:
            run_transport(action, role='decision', sleep=_no_sleep)
        assert info.value is error
        final, final_calls = _budgeted_action('final_advice', ['available'])
        assert final() == 'available'
    assert len(calls) == len(final_calls) == 1
    assert budget.report()['llm_calls'] == 2
    assert budget.report()['diagnostics'][0]['reason'] == 'BUDGET'


def test_budget_rechecked_after_backoff():
    budget = ExecutionBudget(seconds=60, max_calls=3, terminal_calls=1)
    action, calls = _budgeted_action('fund', [_http(503), 'never'])

    def other_worker(_):
        budget.reserve('policy_selector', 10)

    with budget_scope(budget), pytest.raises(HTTPError):
        run_transport(action, role='fund', sleep=other_worker)
    assert len(calls) == 1
    assert budget.report()['diagnostics'][-1]['reason'] == 'BUDGET_AFTER_DELAY'


def test_parallel_recovery_respects_atomic_budget():
    budget = ExecutionBudget(seconds=60, max_calls=7, terminal_calls=1)

    def worker(i):
        action, _ = _budgeted_action('fund', [_http(503), i])
        with budget_scope(budget), task_scope(budget, f'run_{i}'):
            try:
                return run_transport(action, role='fund', sleep=_no_sleep)
            except (HTTPError, RuntimeError):
                return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(worker, range(4)))
    assert any(r is not None for r in results)
    assert budget.report()['llm_calls'] <= 6
    assert budget.can_call()


def test_optional_path_declines_retry():
    action, calls = _action(_http(503), 'never')
    with pytest.raises(HTTPError):
        run_transport(action, role='final_advice', allow_retry=False, sleep=_no_sleep)
    assert len(calls) == 1


def test_real_fund_adapter_recovers_without_executing_a_tool(monkeypatch):
    from agent.node_agents.fund_agent.llm import openai_api as api
    import agent.graph.transport_retry as retry

    monkeypatch.setattr(retry.time, 'sleep', _no_sleep)
    raw = {'status': 'completed', 'output': [{'type': 'function_call',
            'name': 'calculate_test', 'call_id': 'call_1',
            'arguments': '{"arguments": {}}'}]}
    action, calls = _action(_http(503), raw)

    @contextmanager
    def opener(req, *, timeout):
        yield BytesIO(json.dumps(action()).encode())

    monkeypatch.setattr(api, 'urlopen', opener)
    model = api.OpenAIFundModel('fake', 'fake')
    bound = model.bind_tools([{'function': {'name': 'calculate_test',
                                         'parameters': {'type': 'object'}}}])
    budget = ExecutionBudget(seconds=60, max_calls=5, terminal_calls=1)
    with budget_scope(budget):
        result = bound.invoke([('system', 'test'), ('human', '{}')])
    assert result.tool_calls[0]['name'] == 'calculate_test'
    assert not result.invalid_tool_calls
    assert len(calls) == model.calls == budget.report()['llm_calls'] == 2


def test_real_supervisor_decision_retries_transport_not_semantic_selection(monkeypatch):
    from agent.supervisor.engine.decision.selector import OpenAIDecision
    import agent.graph.transport_retry as retry

    monkeypatch.setattr(retry.time, 'sleep', _no_sleep)
    raw = {'status': 'completed', 'output': [{'content': [
        {'type': 'output_text', 'text': '{"route": "general"}'}]}]}
    action, calls = _action(_http(503), raw, raw)
    budget = ExecutionBudget(seconds=60, max_calls=6, terminal_calls=1)

    @contextmanager
    def provider(req, *, timeout):
        yield BytesIO(json.dumps(action()).encode())

    @contextmanager
    def opener(req, *, timeout):
        with budget_scope(budget):
            with model_open(req, timeout=timeout, role='decision', opener=provider) as response:
                yield response

    model = OpenAIDecision(model='fake', key='fake', opener=opener, budget=budget)
    schema = {'type': 'object'}
    assert model._request({}, 'test', schema, 'primary') == {'route': 'general'}
    assert model.attempts == 1 and model.transport_attempts == 2
    assert model._request({}, 'test', schema, 'secondary') == {'route': 'general'}
    assert model.attempts == 2 and model.transport_attempts == 3
    assert len(calls) == budget.report()['llm_calls'] == 3


def test_real_search_selector_shares_transport_allowance(monkeypatch):
    import agent.node_agents.search.selector as selector
    import agent.graph.transport_retry as retry

    monkeypatch.setattr(retry.time, 'sleep', _no_sleep)
    action, calls = _action(_http(503), {'ok': True}, _http(503), 'never')

    @contextmanager
    def provider(req, *, timeout):
        yield BytesIO(json.dumps(action()).encode())

    monkeypatch.setattr(selector, 'urlopen', provider)
    model = selector.OpenAISelector('fake', 'fake')
    allowance = RetryAllowance()
    budget = ExecutionBudget(seconds=60, max_calls=6, terminal_calls=1)
    with budget_scope(budget):
        assert model._send(object(), 'product', allowance=allowance) == {'ok': True}
        with pytest.raises(selector.LiveReviewError, match='REVIEW_OPENAI_HTTP_503'):
            model._send(object(), 'product', allowance=allowance)
    assert len(calls) == model.last_calls == budget.report()['llm_calls'] == 3
