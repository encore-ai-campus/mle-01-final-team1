"""Request-local test boundary. No other service is required by the evaluator.

Guard synchronous Python socket/HTTP/subprocess audit events. The only enabled
HTTP phase is actual Advice or Judge Responses API. Never log request headers,
URLs with parameters, or credentials. Not an OS sandbox for native extensions
or background threads. Optional Langfuse is disabled only within this test case.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import os
import sys
from urllib.parse import urlsplit

from ..common.metrics import check

_SCOPE = ContextVar('final_advice_eval_isolation', default=None)
_PHASE = ContextVar('final_advice_eval_phase', default='local')
_NETWORK = frozenset(('socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname',
                      'socket.gethostbyaddr', 'socket.sendto', 'urllib.Request'))
_PROCESS = frozenset(('subprocess.Popen', 'os.system', 'os.posix_spawn', 'os.exec'))
_API_PHASES = frozenset(('advice_model', 'judge'))


def _responses_url(value):
    try:
        url = urlsplit(value)
        return (url.scheme == 'https' and url.hostname == 'api.openai.com'
                and url.port in (None, 443) and url.username is None and url.password is None
                and url.path == '/v1/responses' and not url.query and not url.fragment)
    except (TypeError, ValueError, AttributeError):
        return False


def _audit(event, args):
    scope = _SCOPE.get()
    if scope is None or event not in _NETWORK | _PROCESS:
        return
    phase = _PHASE.get()
    allowed = (scope['mode'] == 'live' and phase in _API_PHASES and event in _NETWORK)
    if event == 'urllib.Request':
        allowed = allowed and bool(args) and _responses_url(args[0])
        if allowed:
            scope['http_requests'][phase] += 1
    # The actual model/Judge use urllib. Socket events during those phases may
    # include DNS/proxy/TLS. We do not pretend the Python hook is an OS firewall.
    if not allowed:
        scope['blocked'].append({'phase': phase, 'event': event})
        raise PermissionError('Final Advice isolated evaluation: external operation forbidden')


sys.addaudithook(_audit)


@contextmanager
def isolated_scope(mode):
    if mode not in ('fixture', 'live'):
        raise ValueError('explicit fixture/live mode required')
    report = {'mode': mode, 'blocked': [], 'http_requests': {'advice_model': 0, 'judge': 0},
              'boundary': 'synchronous_python_audit_events', 'telemetry_enabled': False}
    scope_token = _SCOPE.set(report)
    phase_token = _PHASE.set('local')
    previous = os.environ.get('LANGFUSE_ENABLED')
    os.environ['LANGFUSE_ENABLED'] = 'false'
    try:
        yield report
    finally:
        if previous is None:
            os.environ.pop('LANGFUSE_ENABLED', None)
        else:
            os.environ['LANGFUSE_ENABLED'] = previous
        _PHASE.reset(phase_token)
        _SCOPE.reset(scope_token)


@contextmanager
def api_phase(phase, *, enabled):
    if phase not in _API_PHASES:
        raise ValueError('unknown API phase')
    token = _PHASE.set(phase if enabled else 'local')
    try:
        yield
    finally:
        _PHASE.reset(token)


def isolated_case(function):
    """Apply to this evaluator only, including its fixed input and guard audit."""
    @wraps(function)
    def wrapped(case, opts):
        with isolated_scope(opts.mode) as report:
            row = function(case, opts)
        ok = not report['blocked']
        row['checks'].append(check('advice_evaluation_isolation', 'grounding', ok,
                                   expected='no external operations outside approved API phases',
                                   actual=report, critical=True))
        row.setdefault('case_metrics', {})['isolation_pass'] = float(ok)
        row['case_metrics']['advice_http_requests'] = report['http_requests']['advice_model']
        row['case_metrics']['judge_http_requests'] = report['http_requests']['judge']
        row.setdefault('observations', {})['isolation'] = report
        # The pre-Judge structural score is updated for the isolation hard gate.
        if not ok:
            row['case_metrics']['answer_contract_pass'] = 0.0
            row.setdefault('actual', {}).get('quality_evaluation', {})['contract_pass'] = False
        return row
    return wrapped
