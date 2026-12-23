"""Bounded retry of read-only model/embedding requests, not agent execution.

Keep the existing response validators and model_open budget accounting. A
logical operation may share one allowance across its semantic repair stages.
"""
from __future__ import annotations

import errno
import json
import math
import socket
import ssl
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException, IncompleteRead, RemoteDisconnected
from urllib.error import HTTPError, URLError

from agent.graph.execution_policy import BudgetExceeded, current_budget

TRANSIENT_HTTP = frozenset({408, 429, 500, 502, 503, 504})
DEFAULT_DELAY_SECONDS = 0.5
MAX_DELAY_SECONDS = 2.0
MIN_RETRY_SECONDS = 2.0
_CONNECTION_ERRNOS = frozenset({errno.ECONNRESET, errno.ECONNABORTED,
                                errno.ECONNREFUSED, errno.EPIPE,
                                errno.ENETUNREACH, errno.EHOSTUNREACH})
_TRANSPORT_ERRORS = (HTTPError, URLError, OSError, HTTPException)


@dataclass
class RetryAllowance:
    """Owned by one logical operation; never shared globally or between users."""
    used: bool = False


def is_timeout(exc):
    root = exc.reason if isinstance(exc, URLError) else exc
    return isinstance(root, TimeoutError)


def classify_transport(exc):
    """Return a safe category; unknown errors are never guessed to be transient."""
    if isinstance(exc, HTTPError):
        # The bounded body is used only for classification and never logged.
        # A bare 429 is still eligible; explicit hard quota failures are not.
        if exc.code == 429 and exc.fp is not None:
            try:
                payload = json.loads(exc.read(4096))
                error = payload.get('error') if isinstance(payload, dict) else None
                if isinstance(error, dict) and any(error.get(key) in (
                        'insufficient_quota', 'billing_hard_limit_reached', 'billing_not_active'
                ) for key in ('code', 'type')):
                    return 'HTTP_429_HARD_QUOTA', False
            except (ValueError, TypeError, OSError, HTTPException):
                pass
        if exc.code in TRANSIENT_HTTP:
            return f'HTTP_{exc.code}', True
        return f'HTTP_{exc.code}', False
    root = exc.reason if isinstance(exc, URLError) else exc
    if is_timeout(exc):
        return 'TIMEOUT', False
    if isinstance(root, ssl.SSLError):
        return 'TLS_ERROR', False
    if isinstance(root, socket.gaierror):
        return 'DNS_ERROR', root.errno == socket.EAI_AGAIN
    if isinstance(root, (ConnectionResetError, ConnectionAbortedError,
                         ConnectionRefusedError, BrokenPipeError,
                         RemoteDisconnected, IncompleteRead)):
        return 'CONNECTION_INTERRUPTED', True
    if isinstance(root, OSError) and root.errno in _CONNECTION_ERRNOS:
        return 'CONNECTION_INTERRUPTED', True
    return 'TRANSPORT_UNCLASSIFIED', False


def _delay(exc):
    if not isinstance(exc, HTTPError) or exc.headers is None:
        return DEFAULT_DELAY_SECONDS
    if str(exc.headers.get('x-should-retry', '')).lower() == 'false':
        return None
    value = exc.headers.get('Retry-After')
    if value is None:
        return DEFAULT_DELAY_SECONDS
    try:
        seconds = float(value)
    except (ValueError, TypeError):
        try:
            target = parsedate_to_datetime(value)
            if target.tzinfo is None:
                target = target.replace(tzinfo=timezone.utc)
            seconds = (target - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    if not math.isfinite(seconds) or seconds > MAX_DELAY_SECONDS:
        return None
    return max(DEFAULT_DELAY_SECONDS, seconds)


def _capacity(budget, role, delay, *, counts_llm):
    if budget is None:
        return True
    seconds = MIN_RETRY_SECONDS + delay
    if role == 'final_advice':
        capacity = budget.planning_capacity()
        return capacity['remaining_seconds'] >= seconds and capacity['remaining_calls'] >= 1
    return budget.can_work(min_seconds=seconds, min_calls=int(counts_llm))


def run_transport(action, *, role, allowance=None, budget=None, counts_llm=True,
                  allow_retry=True, sleep=None):
    """One initial call plus at most one admitted transient retry.

    `action` must only issue/read a remote inference or embedding request. It
    must NOT run tools, write a profile, publish state, or execute a graph node.
    The action uses model_open for every LLM HTTP attempt; this helper never
    reserves a second slot. On denied retry preserve the original exception.
    """
    budget = current_budget() if budget is None else budget
    allowance = RetryAllowance() if allowance is None else allowance
    sleep = time.sleep if sleep is None else sleep

    def note(code, **fields):
        if budget is not None:
            budget.note(code, role=role, **fields)

    try:
        return action()
    except _TRANSPORT_ERRORS as exc:
        category, transient = classify_transport(exc)
        if not transient or not allow_retry:
            note('TRANSPORT_FAILURE', cause=category, retryable=transient)
            raise
        if allowance.used:
            note('TRANSPORT_RETRY_SKIPPED', cause=category, reason='ALLOWANCE_USED')
            raise
        delay = _delay(exc)
        if delay is None:
            note('TRANSPORT_RETRY_SKIPPED', cause=category, reason='PROVIDER_DELAY_OR_DENIAL')
            raise
        if not _capacity(budget, role, delay, counts_llm=counts_llm):
            note('TRANSPORT_RETRY_SKIPPED', cause=category, reason='BUDGET')
            raise
        allowance.used = True
        started = time.monotonic()
        sleep(delay)
        if not _capacity(budget, role, 0, counts_llm=counts_llm):
            note('TRANSPORT_RETRY_SKIPPED', cause=category, reason='BUDGET_AFTER_DELAY')
            raise
        note('TRANSPORT_RETRY_STARTED', cause=category, delay_ms=round(delay * 1000))
        try:
            result = action()
        except BudgetExceeded:
            note('TRANSPORT_RETRY_FAILED', cause=category, final_cause='BUDGET',
                 elapsed_ms=round((time.monotonic() - started) * 1000))
            raise
        except Exception as final:
            final_category = (classify_transport(final)[0]
                              if isinstance(final, _TRANSPORT_ERRORS) else 'RESPONSE_OR_OTHER_ERROR')
            note('TRANSPORT_RETRY_FAILED', cause=category, final_cause=final_category,
                 elapsed_ms=round((time.monotonic() - started) * 1000))
            raise
        note('TRANSPORT_RETRY_RESPONSE', cause=category,
             elapsed_ms=round((time.monotonic() - started) * 1000))
        return result
