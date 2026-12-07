"""Strict allowlist for operational observations; never export raw financial State."""
from __future__ import annotations

from contextlib import contextmanager
import json
import re
import logging
from queue import Queue, Full
from threading import Lock, Thread

STATE_EVENT_ATTRIBUTE = 'langfuse.observation.metadata.state_event'
MAX_BATCH_EVENTS = 16
MAX_ATTRIBUTE_BYTES = 32768
LOG = logging.getLogger(__name__)
STATE_FIELDS = frozenset({
    'messages', 'conversation_summary', 'consultation_id', 'turn_id', 'phase',
    'basic_profile', 'financial_profile', 'scenario_state', 'memory',
    'consultation_context', 'intent', 'execution_plan', 'pending_input',
    'agent_results', 'review_results', 'superseded_results', 'final_advice',
    'post_response', 'basic_profile_changes', 'financial_profile_changes',
    'memory_candidates', 'agent_outbox', 'workflow_report', 'advice_draft',
})
GRAPH_NODES = frozenset({
    'entry', 'context_loader', 'supervisor', 'plan_validator', 'dispatcher',
    'task_runner', 'skip_unavailable', 'collector', 'replan_execution',
    'replan_review', 'evidence', 'reflection', 'final_advice_stage',
    'output_guard', 'renderer', 'ask_user', 'clarify_work', 'safe_fallback',
    'comparison',
})
NODE_AGENTS = {
    'supervisor': frozenset({'supervisor'}),
    'supervisor.profile_agent': frozenset({'profile'}),
    'task_runner': frozenset({'product', 'policy', 'fund'}),
    'evidence': frozenset({'evidence'}),
    'reflection': frozenset({'reflection'}),
    'final_advice_stage': frozenset({'final_advice'}),
    'safe_fallback': frozenset({'final_advice'}),
}
AGENT_STATUSES = frozenset({'running', 'completed', 'failed', 'needs_input', 'skipped', 'cancelled'})
PHASES = frozenset({'planning', 'executing', 'composing', 'waiting_for_user', 'failed', 'completed',
                    'reviewing', 'validating', 'collecting', 'ready', 'initializing'})
COUNT_STATUSES = frozenset({'pending', 'running', 'completed', 'failed', 'needs_input', 'skipped', 'resolved', 'cancelled', 'rejected'})
REPORT_STATUSES = frozenset({'running', 'completed', 'partial', 'failed', 'waiting_for_user', 'connection_check_completed'})
KINDS = frozenset({'missing', 'null', 'mapping', 'sequence', 'text', 'number', 'boolean', 'object'})
_TIMESTAMP = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$')
_RUN_ID = re.compile(r'^obs_[0-9a-f]{32}$')
_EXEC_ID = re.compile(r'^(?:run|exec)_[0-9a-f]{32}$')
_REF = re.compile(r'^[0-9a-f]{16}$')


def _is_token(value, allowed):
    return isinstance(value, str) and value in allowed


def _match(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _integer(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def _names(value, allowed):
    if not isinstance(value, list):
        return []
    return sorted({v for v in value if _is_token(v, allowed)})


def _description(raw, field):
    if not isinstance(raw, dict) or not _is_token(raw.get('kind'), KINDS):
        return None
    result = {'kind': raw['kind']}
    if result['kind'] in {'mapping', 'sequence'} and _integer(raw.get('size')):
        result['size'] = raw['size']
    if field == 'phase' and _is_token(raw.get('phase'), PHASES):
        result['phase'] = raw['phase']
    if field == 'execution_plan' and _integer(raw.get('revision')):
        result['revision'] = raw['revision']
    if field in {'execution_plan', 'agent_results', 'pending_input'} and isinstance(raw.get('status_counts'), dict):
        result['status_counts'] = {k: v for k, v in raw['status_counts'].items()
                                   if _is_token(k, COUNT_STATUSES) and _integer(v)}
    if field == 'scenario_state' and _integer(raw.get('scenario_count')):
        result['scenario_count'] = raw['scenario_count']
    if field == 'workflow_report' and _is_token(raw.get('status'), REPORT_STATUSES):
        result['status'] = raw['status']
    return result


def clean_trace_event(raw):
    """Reconstruct approved shapes rather than trusting arbitrary metadata values."""
    if not isinstance(raw, dict):
        return None
    kind = raw.get('event')
    if not (_match(raw.get('run_id'), _RUN_ID) and _match(raw.get('timestamp'), _TIMESTAMP)
            and _integer(raw.get('sequence'))):
        return None
    base = {k: raw[k] for k in ('event', 'run_id', 'timestamp', 'sequence')}
    if isinstance(kind, str) and kind.startswith('agent.'):
        node, agent, status = raw.get('node'), raw.get('agent'), raw.get('status')
        if not (_is_token(node, NODE_AGENTS) and _is_token(agent, NODE_AGENTS[node])
                and _is_token(status, AGENT_STATUSES) and _match(raw.get('execution_id'), _EXEC_ID)):
            return None
        expected = 'agent.started' if status == 'running' else 'agent.' + status
        if kind != expected:
            return None
        base.update(node=node, agent=agent, status=status, execution_id=raw['execution_id'])
        for field in ('task_ref', 'scenario_ref'):
            if _match(raw.get(field), _REF):
                base[field] = raw[field]
        if _integer(raw.get('duration_ms')):
            base['duration_ms'] = raw['duration_ms']
        if _integer(raw.get('plan_revision')):
            base['plan_revision'] = raw['plan_revision']
        return base
    if kind == 'trace.gap':
        if not _integer(raw.get('dropped')):
            return None
        return {**base, 'dropped': raw['dropped']}
    if kind not in ('state.update', 'state.initial', 'state.merged') or not _integer(raw.get('step')):
        return None
    base['step'] = raw['step']
    if kind == 'state.update':
        if not _is_token(raw.get('node'), GRAPH_NODES):
            return None
        base.update(node=raw['node'], fields=_names(raw.get('fields'), STATE_FIELDS))
        if raw['node'] == 'task_runner' and _match(raw.get('execution_id'), _EXEC_ID):
            base['execution_id'] = raw['execution_id']
        return base
    if _is_token(raw.get('observed_at'), GRAPH_NODES | {'final_output'}):
        base['observed_at'] = raw['observed_at']
    base['sources'] = _names(raw.get('sources'), GRAPH_NODES)
    base['changes'] = []
    seen = set()
    changes = raw.get('changes')
    for change in changes if isinstance(changes, list) else []:
        if not isinstance(change, dict):
            continue
        field, action = change.get('field'), change.get('action')
        if not (_is_token(field, STATE_FIELDS) and field not in seen and
                _is_token(action, {'added', 'removed', 'changed', 'unknown'})):
            continue
        before, after = _description(change.get('before'), field), _description(change.get('after'), field)
        if before is not None and after is not None:
            seen.add(field)
            base['changes'].append(dict(field=field, action=action, before=before, after=after))
    return base


def clean_trace_attribute(value):
    """Allow only bounded safe event batches, including old single-event records."""
    if not isinstance(value, str) or len(value) > MAX_ATTRIBUTE_BYTES:
        return None
    try:
        decoded = json.loads(value)
        if not isinstance(decoded, list) or not 1 <= len(decoded) <= MAX_BATCH_EVENTS:
            return None
        safe = [event for row in decoded if (event := clean_trace_event(row)) is not None]
        return json.dumps(safe, separators=(',', ':')) if safe else None
    except (ValueError, TypeError, OverflowError):
        return None


@contextmanager
def trace_scope(enabled):
    """One parent span keeps the existing LangChain callback and worker in one trace."""
    cm = target = None
    entered = False
    if enabled:
        try:
            from langfuse import get_client
            client = get_client()
            cm = client.start_as_current_observation(name='consultation_observability', as_type='span')
            span = cm.__enter__()
            entered = True
            trace_id, span_id = span.trace_id, span.id
            if _match(trace_id, re.compile(r'^[0-9a-f]{32}$')) and _match(span_id, re.compile(r'^[0-9a-f]{16}$')):
                target = (client, {'trace_id': trace_id, 'parent_span_id': span_id})
        except Exception:
            target = None
    try:
        yield target
    finally:
        if entered:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass


def _batches(events):
    """Project again off-path and stay below the existing mask size limit."""
    batch, size = [], 2
    for row in events:
        safe = clean_trace_event(row)
        if safe is None:
            continue
        encoded = json.dumps(safe, separators=(',', ':'))
        extra = len(encoded) + 1
        if extra + 2 > MAX_ATTRIBUTE_BYTES:
            continue
        if batch and (len(batch) >= MAX_BATCH_EVENTS or size + extra > MAX_ATTRIBUTE_BYTES):
            yield batch
            batch, size = [], 2
        batch.append(safe)
        size += extra
    if batch:
        yield batch


def export_events(target, events):
    """Runs only in the telemetry worker, not inside the graph or budget path."""
    client, trace_context = target
    for batch in _batches(events):
        try:
            with client.start_as_current_observation(name='state.timeline', as_type='span',
                                                     trace_context=trace_context) as span:
                span.update(metadata={'state_event': batch})
        except Exception:
            # Never retry in the consultation path or log payloads/exceptions.
            continue


class TraceExporter:
    """One process-local daemon; bounded, best-effort queue of safe event batches.

    A slow/broken telemetry service cannot delay a graph or grow an unbounded queue.
    Pending telemetry may be lost at shutdown; this is not business-critical data.
    """
    def __init__(self, limit=16, export=None):
        self._queue = Queue(maxsize=limit)
        self._export = export if export is not None else export_events
        self._lock = Lock()
        self._worker = None

    def submit(self, target, events):
        if not events:
            return True
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = Thread(target=self._loop, name='consultation-trace-export', daemon=True)
                self._worker.start()
        try:
            self._queue.put_nowait((target, events))
            return True
        except Full:
            return False

    def _loop(self):
        while True:
            target, events = self._queue.get()
            try:
                self._export(target, events)
            except Exception:
                pass
            finally:
                self._queue.task_done()


_EXPORTER = TraceExporter()


def enqueue_trace(target, events):
    """Non-blocking handoff. All State values were removed before this boundary."""
    try:
        if not _EXPORTER.submit(target, events):
            LOG.warning('Consultation observability queue full; safe trace batch dropped')
    except Exception:
        pass
