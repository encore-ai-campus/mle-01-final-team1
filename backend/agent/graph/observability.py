"""Request-local graph observation and safe public progress events."""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from datetime import datetime, timezone
from functools import wraps
import hashlib
import hmac
import re
from threading import Lock
from time import monotonic
from uuid import uuid4

from agent.dev_evaluation.local_trace import wrap_node

from services.state_observability import (
    STATE_FIELDS, NODE_AGENTS, AGENT_STATUSES, PHASES, COUNT_STATUSES, REPORT_STATUSES,
    clean_trace_event, enqueue_trace, trace_scope,
)

CONFIG_KEY = 'consultation_observation'
_TASK_RUN = re.compile(r'^run_[0-9a-f]{32}$')
_MISSING = object()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')


class ObservationRun:
    """No global user/session state. Both sinks receive only projected data."""
    def __init__(self, progress_sink=None):
        self.run_id = 'obs_' + uuid4().hex
        self._salt = uuid4().bytes
        self._sink = progress_sink
        self._lock = Lock()
        self._public_seq = 0
        self._trace_seq = 0
        self._trace_enabled = False
        self._trace_pending = deque(maxlen=1024)
        self._trace_dropped = 0
        self._state_lock = Lock()
        self._previous = None
        self._step = -1
        self._sources = set()
        self._written = set()

    def enable_trace(self, enabled):
        self._trace_enabled = bool(enabled)

    def alias(self, value):
        if not isinstance(value, str) or not value:
            return None
        return hmac.new(self._salt, value.encode('utf-8', errors='replace'), hashlib.sha256).hexdigest()[:16]

    def emit(self, event, *, public=False, trace=True, **fields):
        """Ordering is serialized across parallel task_runner threads."""
        try:
            with self._lock:
                base = dict(event=event, run_id=self.run_id, timestamp=_now(), **fields)
                if trace and self._trace_enabled:
                    self._trace_seq += 1
                    safe = clean_trace_event({**base, 'sequence': self._trace_seq})
                    if safe is not None:
                        if len(self._trace_pending) == self._trace_pending.maxlen:
                            self._trace_dropped += 1
                        self._trace_pending.append(safe)
                if public and self._sink is not None:
                    self._public_seq += 1
                    payload = {**base, 'sequence': self._public_seq}
                    if event.startswith('agent.'):
                        payload = clean_trace_event(payload)
                    if payload is not None:
                        self._sink(payload)
        except Exception:
            # A failing telemetry sink cannot fail an agent or mutate its result.
            pass

    def drain_trace(self):
        with self._lock:
            pending = list(self._trace_pending)
            self._trace_pending.clear()
            if self._trace_dropped:
                self._trace_seq += 1
                pending.append(dict(event='trace.gap', run_id=self.run_id,
                                    timestamp=_now(), sequence=self._trace_seq,
                                    dropped=self._trace_dropped))
                self._trace_dropped = 0
            return pending

    def observe_boundary(self, node, state):
        """Full State at a real node entry or final graph output, not Send payload.

        Store only structural descriptions, never raw State or nested fingerprints.
        A channel written with identical safe descriptions is marked unknown.
        """
        if not self._trace_enabled or node == 'task_runner' or not isinstance(state, Mapping):
            return
        try:
            with self._state_lock:
                initial = self._previous is None
                previous = self._previous or {}
                present = STATE_FIELDS.intersection(state)
                # No recursive traversal or serialization. Inspect only first snapshot,
                # pending write keys and keys added/removed from the full State.
                fields = present if initial else self._written | (set(previous) ^ present)
                current = dict(previous)
                changes = []
                for field in sorted(fields):
                    before = previous.get(field, {'kind': 'missing'})
                    after = _describe(field, state[field]) if field in present else {'kind': 'missing'}
                    if field not in present:
                        current.pop(field, None)
                    else:
                        current[field] = after
                    if field not in previous and field not in present:
                        continue
                    if field not in previous:
                        action = 'added'
                    elif field not in present:
                        action = 'removed'
                    elif before != after:
                        action = 'changed'
                    else:
                        # A declared write can change a value without changing its
                        # safe shape. Do not falsely claim equality or a value diff.
                        action = 'unknown'
                    changes.append(dict(field=field, action=action, before=before, after=after))
                if initial or self._sources or changes or node == 'final_output':
                    self._step += 1
                    self.emit('state.initial' if initial else 'state.merged', step=self._step,
                              observed_at=node, sources=sorted(self._sources), changes=changes)
                    self._previous = current
                    self._written.clear()
                    self._sources.clear()
        except Exception:
            pass

    def observe_write(self, node, result, identity=None):
        """Capture declared graph writes (including Command.update), not raw data."""
        if not self._trace_enabled:
            return
        try:
            update = result if isinstance(result, Mapping) else getattr(result, 'update', None)
            fields = _written_fields(update)
            if not fields:
                return
            with self._state_lock:
                self._sources.add(node)
                self._written.update(fields)
                extra = {}
                if node == 'task_runner' and identity is not None:
                    extra['execution_id'] = identity['execution_id']
                self.emit('state.update', step=self._step + 1, node=node, fields=fields, **extra)
        except Exception:
            pass

    def run_event(self, status):
        events = {'running': 'run.started', 'completed': 'run.completed',
                  'partial': 'run.completed', 'waiting_for_user': 'run.waiting_for_input',
                  'failed': 'run.failed', 'cancelled': 'run.cancelled'}
        if isinstance(status, str) and status in events:
            self.emit(events[status], public=True, trace=False, status=status)


def _current_run():
    try:
        from langgraph.config import get_config
        obj = (get_config().get('configurable') or {}).get(CONFIG_KEY)
        return obj if isinstance(obj, ObservationRun) else None
    except Exception:
        return None


def _identity(run, node, state):
    execution_id = 'exec_' + uuid4().hex
    if node != 'task_runner':
        return {'agent': next(iter(NODE_AGENTS[node])), 'node': node, 'execution_id': execution_id}
    if not isinstance(state, Mapping):
        return None
    agent, data = state.get('agent'), state.get('agent_input')
    if not isinstance(agent, str) or agent not in NODE_AGENTS[node] or not isinstance(data, Mapping):
        return None
    task_run = data.get('run_id')
    if isinstance(task_run, str) and _TASK_RUN.fullmatch(task_run):
        execution_id = task_run
    result = dict(agent=agent, node=node, execution_id=execution_id)
    for source, target in (('task_id', 'task_ref'), ('scenario_id', 'scenario_ref')):
        ref = run.alias(data.get(source))
        if ref is not None:
            result[target] = ref
    revision = data.get('plan_revision')
    if type(revision) is int and 0 <= revision <= 2**53 - 1:
        result['plan_revision'] = revision
    return result


def _node_status(node, result):
    update = result if isinstance(result, Mapping) else getattr(result, 'update', None)
    if not isinstance(update, Mapping):
        return 'completed'
    if node == 'task_runner':
        rows = update.get('agent_outbox') or []
        status = rows[0].get('status') if rows and isinstance(rows[0], Mapping) else None
        return status if isinstance(status, str) and status in {'completed', 'failed', 'needs_input'} else 'failed'
    report = update.get('workflow_report') or {}
    stages = report.get('stages') or [] if isinstance(report, Mapping) else []
    expected = 'final_advice' if node == 'final_advice_stage' else node
    for stage in reversed(stages):
        if isinstance(stage, Mapping) and stage.get('stage') == expected:
            status = stage.get('status')
            if isinstance(status, str) and status in AGENT_STATUSES - {'running'}:
                return status
            break
    return 'completed'


def observe_node(node):
    """Observe registered top-level nodes without changing their input or return.

    Administrative nodes contribute state writes only; logical agents also publish
    progress. No new nodes, edges, LLM calls or graph invocations are introduced.
    """
    def decorate(fn):
        fn = wrap_node(node, fn)
        @wraps(fn)
        def wrapped(*args, **kwargs):
            run = _current_run()
            if run is None:
                return fn(*args, **kwargs)
            state = args[0] if args else kwargs.get('state')
            run.observe_boundary(node, state)
            identity = None
            if node in NODE_AGENTS:
                try:
                    identity = _identity(run, node, state)
                except Exception:
                    pass
            if identity is None:
                result = fn(*args, **kwargs)
                run.observe_write(node, result)
                return result
            started = monotonic()
            run.emit('agent.started', public=True, status='running', **identity)
            status = 'failed'
            try:
                result = fn(*args, **kwargs)
                run.observe_write(node, result, identity)
                try:
                    status = _node_status(node, result)
                except Exception:
                    status = 'completed'
                return result
            except BaseException as exc:
                if not isinstance(exc, Exception):
                    status = 'cancelled'
                raise
            finally:
                run.emit('agent.' + status, public=True, status=status,
                         duration_ms=max(0, round((monotonic() - started) * 1000)), **identity)
        return wrapped
    return decorate


def _status_counts(rows):
    # All current plans are bounded. Avoid a large scan if a future caller changes that.
    if len(rows) > 256:
        return None
    counts = {}
    for row in rows:
        status = row.get('status') if isinstance(row, Mapping) else None
        if isinstance(status, str) and status in COUNT_STATUSES:
            counts[status] = counts.get(status, 0) + 1
    return counts



def observe_profile_port(ports):
    """Profile is a real Supervisor port, not a fake top-level graph node.

    Capture the parent invocation here; nested Supervisor graphs need not propagate
    the observer config to the Profile callable. Do not instrument raw DB reads.
    """
    run = _current_run()
    if run is None:
        return ports
    try:
        from dataclasses import is_dataclass, replace
        original = getattr(ports, 'profile_agent', None)
        if not is_dataclass(ports) or not callable(original):
            return ports

        @wraps(original)
        def observed(*args, **kwargs):
            identity = {'node': 'supervisor.profile_agent', 'agent': 'profile',
                        'execution_id': 'exec_' + uuid4().hex}
            started = monotonic()
            run.emit('agent.started', public=True, status='running', **identity)
            status = 'failed'
            try:
                result = original(*args, **kwargs)
                # This marks the actual agent call, not the Supervisor's later
                # validation/approval decision about its returned profile.
                status = 'completed'
                return result
            except BaseException as exc:
                if not isinstance(exc, Exception):
                    status = 'cancelled'
                raise
            finally:
                run.emit('agent.' + status, public=True, status=status,
                         duration_ms=max(0, round((monotonic() - started) * 1000)), **identity)

        return replace(ports, profile_agent=observed)
    except Exception:
        return ports


def _describe(field, value):
    if value is _MISSING:
        return {'kind': 'missing'}
    if value is None:
        return {'kind': 'null'}
    if isinstance(value, Mapping):
        result = {'kind': 'mapping', 'size': len(value)}
        if field == 'execution_plan':
            revision = value.get('revision')
            if type(revision) is int and 0 <= revision <= 2**53 - 1:
                result['revision'] = revision
            tasks = value.get('tasks')
            if isinstance(tasks, list):
                counts = _status_counts(tasks)
                if counts is not None:
                    result['status_counts'] = counts
        elif field == 'agent_results':
            counts = _status_counts(value.values())
            if counts is not None:
                result['status_counts'] = counts
        elif field == 'scenario_state' and isinstance(value.get('scenarios'), list):
            result['scenario_count'] = len(value['scenarios'])
        elif field == 'workflow_report':
            status = value.get('status')
            if isinstance(status, str) and status in REPORT_STATUSES:
                result['status'] = status
        return result
    if isinstance(value, (list, tuple, set, frozenset)):
        result = {'kind': 'sequence', 'size': len(value)}
        if field == 'pending_input':
            counts = _status_counts(value)
            if counts is not None:
                result['status_counts'] = counts
        return result
    if isinstance(value, str):
        result = {'kind': 'text'}
        if field == 'phase' and value in PHASES:
            result['phase'] = value
        return result
    if isinstance(value, bool):
        return {'kind': 'boolean'}
    if isinstance(value, (int, float)):
        return {'kind': 'number'}
    return {'kind': 'object'}


def _written_fields(update):
    if isinstance(update, Mapping):
        return sorted(STATE_FIELDS.intersection(update))
    if isinstance(update, (list, tuple)):
        return sorted({field for item in update for field in _written_fields(item)})
    return []


def invoke_observed(graph, state, *, config, observation=None, trace_enabled=False):
    """Always use the same single CompiledStateGraph.invoke as main.

    The evaluation wrapper still receives the exact graph result/exception.
    New Langfuse export runs off the graph thread on a bounded handoff.
    """
    if observation is None and not trace_enabled:
        return graph.invoke(state, config=config)
    run = observation if observation is not None else ObservationRun()
    cfg = {**config, 'configurable': {**(config.get('configurable') or {}), CONFIG_KEY: run}}
    if not trace_enabled:
        run.enable_trace(False)
        return graph.invoke(state, config=cfg)
    target = None
    try:
        with trace_scope(True) as target:
            run.enable_trace(target is not None)
            result = graph.invoke(state, config=cfg)
            run.observe_boundary('final_output', result)
            return result
    finally:
        # Preserve graph errors and results. No SDK I/O, flush, or queue wait here.
        if target is not None:
            try:
                enqueue_trace(target, run.drain_trace())
            except Exception:
                pass
