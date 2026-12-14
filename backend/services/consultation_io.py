"""Safe cloud projection and request-local Langfuse spans.

No raw input/output, user identifiers, amounts, prompts, or memory contents are
exported. Local detail mode NEVER widens the cloud projection. Uses the existing
masked SDK client and its batch processor; no flush or network call per span.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from functools import lru_cache
from threading import Lock
import json
import math
import os
import re
import logging

LOG = logging.getLogger(__name__)
INPUT_META = 'langfuse.observation.metadata.consultation_input'
OUTPUT_META = 'langfuse.observation.metadata.consultation_output'
LINK_META = 'langfuse.observation.metadata.local_trace_id'
SPAN_META = 'langfuse.observation.metadata.local_span_id'
INPUT_ATTR = 'langfuse.observation.input'
OUTPUT_ATTR = 'langfuse.observation.output'
SCHEMA = 'consultation.io.v1'
MAX_ROWS = 128
MAX_DEPTH = 12
MAX_CHILDREN = 16
MAX_ITEMS = 3
MAX_BYTES = 24576
MAX_SPANS = 256
_INDEX = re.compile(r'^\[(?:0|1|2)\]$')
_TRACE = re.compile(r'^trace_[0-9a-f]{32}$')
_SPAN = re.compile(r'^span_[0-9a-f]{16}$')
_OTEL_TRACE = re.compile(r'^[0-9a-f]{32}$')
_OTEL_SPAN = re.compile(r'^[0-9a-f]{16}$')
_KINDS = frozenset(('mapping', 'sequence', 'text', 'number', 'boolean', 'null', 'object'))
# These maps are keyed by task IDs or profile fields. Only list positions or
# explicitly known field names are exported, never arbitrary dictionary keys.
_DYNAMIC = frozenset(('agent_results', 'review_results', 'results', 'reviews', 'tasks', 'input_availability', 'blocked_tasks'))
_LIST_FIELDS = frozenset(('fields', 'required_fields', 'optional_fields', 'needed_fields', 'missing_info', 'missing_required_fields', 'missing_optional_fields', 'writes', 'fact_fields', 'depends_on', 'product_types'))
_EXTRA_KEYS = frozenset('''field_status results reviews plan_revision phase status count error_type acceptance passed issues tasks waves replans execution_waves fact_fields fact_limit user_query product_types requested_limit value_ref eligibility_status selected_rate_option_id candidate_scope template_task_id data changes scope reason error_code missing_requirements missing_sources assumption assumptions resolved_fields verified_fields stage_deltas input_availability profile_registration_suggestions composition_history tool_calls tool_name output_guard status_counts domain method search_meta total_tokens comparison_status selected_count retrieved_count reviewed_count excluded_count unknown_filter_count branch_count age_limit_flag filter_op product_type_code kind source_type calculation_type calculation_evidence tool parameters metric amount value condition_key field path operator rate_type term_months type name operation query candidate_count task_count scenario_count error route next_node stage validation mode planning review_results profile_match public_reference'''.split())
_EXTRA_ENUMS = frozenset('''deposit savings loan insurance credit installment pension eq ne lt le gt ge lte gte in contains min max asc desc fixed variable simple compound public_rate local_trace_only returned_record available missing ambiguous confirmed unconfirmed passed revise rejected needs_check partial needs_input no_match found completed failed waiting_for_user skipped cancelled pending running not_requested not_available not_applicable connection_check_completed ValueError TypeError RuntimeError KeyError AttributeError TimeoutError ConnectionError OSError PermissionError ModuleNotFoundError ImportError KeyboardInterrupt'''.split())
_EXTRA_ENUM_KEYS = frozenset('acceptance eligibility_status field_status profile_match public_reference product_types product_type_code condition_key filter_op op operator error_type'.split())
_NODES = frozenset('entry context_loader supervisor plan_validator dispatcher task_runner skip_unavailable collector replan_execution replan_review final_advice_stage output_guard renderer ask_user clarify_work safe_fallback comparison'.split())
_STEPS = frozenset('initial_memory prior_advice_snapshot reason tools plan finalize template_route requirements_gate template_compile context_join'.split())
_PORTS = {
    'profile_agent': ('profile.prepare', 'agent'),
    'get_profile_fields': ('profile.read_fields', 'tool'),
    'get_profile_change_snapshot': ('profile.read_change_snapshot', 'tool'),
    'retrieve_memory': ('memory.retrieve', 'retriever'),
    'load_memory_context': ('memory.prefetch', 'retriever'),
    'load_advice_snapshot': ('memory.read_advice_snapshot', 'retriever'),
}


@lru_cache(maxsize=1)
def _contract():
    # Single source of truth for the existing local structural contract. Lazy
    # import avoids a cycle with local_trace's optional cloud sink.
    from agent.dev_evaluation import local_trace as tr
    known = tr._STRUCT | _EXTRA_KEYS
    fields = tr._FIELDS
    dotted = frozenset(f'{prefix}.{field}' for prefix in ('basic_profile', 'financial_profile') for field in fields)
    return known | dotted, tr._ENUM_KEYS | _EXTRA_ENUM_KEYS, tr._ENUMS | _EXTRA_ENUMS, tr._COUNTS, tr._BOOL_KEYS, fields | dotted, tr._key_sensitive


def _field_name(key, known, sensitive):
    return isinstance(key, str) and key in known and not sensitive(key)


def _semantic_key(path):
    return next((key for key in reversed(path) if not _INDEX.fullmatch(key)), '')


def _is_small_int(value):
    return type(value) is int and 0 <= value <= 1_000_000


def _safe_value(value, path, contract):
    known, enum_keys, enums, counts, bools, fields, sensitive = contract
    key = _semantic_key(path)
    if key in counts or key in {'task_count', 'scenario_count', 'branch_count', 'registration_count'}:
        if _is_small_int(value):
            return value
        if key in {'duration_ms', 'elapsed_ms', 'elapsed_seconds'} and type(value) is float and math.isfinite(value) and 0 <= value <= 1_000_000:
            return round(value, 2)
    if key in bools and type(value) is bool:
        return value
    if isinstance(value, str):
        if key in enum_keys or 'field_status' in path:
            if value in enums:
                return value
        if key in _LIST_FIELDS and _field_name(value, known | fields, sensitive):
            return value
    return None


def project(value):
    """Breadth-first bounded field descriptions of an actual observed payload.

    Unknown keys and values are never copied. List positions are local to this
    payload. A count is actual container length, not an eligibility assertion.
    """
    contract = _contract()
    known, _, _, _, _, _, sensitive = contract
    queue = deque([((), value)])
    rows = []
    truncated = False
    while queue and len(rows) < MAX_ROWS:
        path, item = queue.popleft()
        row = {'path': list(path)}
        if isinstance(item, Mapping):
            row.update(kind='mapping', count=min(len(item), 1_000_000))
            children = []
            # Use known fields before unknown-key dynamic maps; no raw task IDs.
            for i, (key, val) in enumerate(item.items()):
                if i >= 96:
                    truncated = True
                    break
                if _field_name(key, known, sensitive):
                    children.append((key, val))
                    if len(children) >= MAX_CHILDREN:
                        truncated = True
                        break
            if _semantic_key(path) in _DYNAMIC and not children:
                for i, (_, val) in enumerate(item.items()):
                    if i >= MAX_ITEMS:
                        truncated = True
                        break
                    children.append((f'[{i}]', val))
            if len(path) < MAX_DEPTH:
                queue.extend((path + (key,), val) for key, val in children)
            elif children:
                truncated = True
        elif isinstance(item, (list, tuple)):
            row.update(kind='sequence', count=min(len(item), 1_000_000))
            if len(path) < MAX_DEPTH:
                queue.extend((path + (f'[{i}]',), item[i]) for i in range(min(len(item), MAX_ITEMS)))
            if len(item) > MAX_ITEMS or (item and len(path) >= MAX_DEPTH):
                truncated = True
        else:
            kind = 'null' if item is None else 'boolean' if type(item) is bool else 'number' if type(item) in (int, float) else 'text' if isinstance(item, str) else 'object'
            row['kind'] = kind
            safe = _safe_value(item, path, contract)
            if safe is not None:
                row['value'] = safe
        rows.append(row)
    payload = {'schema': SCHEMA, 'fields': rows, 'truncated': truncated or bool(queue)}
    # Bound encoded data before handing to the SDK; never slice a JSON string.
    while len(json.dumps(payload, separators=(',', ':'), ensure_ascii=True)) > MAX_BYTES and rows:
        rows.pop()
        payload['truncated'] = True
    return payload


def clean_io_attribute(value):
    """Export-stage allowlist: convert only canonical descriptions to native I/O.

    Even a forged metadata attribute cannot authorize raw payload attributes.
    Reconstruct output rather than forwarding unknown keys/values.
    """
    if not isinstance(value, str) or len(value) > MAX_BYTES:
        return None
    try:
        obj = json.loads(value)
        if not isinstance(obj, dict) or obj.get('schema') != SCHEMA or type(obj.get('truncated')) is not bool:
            return None
        rows = obj.get('fields')
        if not isinstance(rows, list) or not rows or len(rows) > MAX_ROWS:
            return None
        contract = _contract()
        known, _, _, _, _, _, sensitive = contract
        fields = {}
        for row in rows:
            if not isinstance(row, dict):
                return None
            path, kind = row.get('path'), row.get('kind')
            if not isinstance(path, list) or len(path) > MAX_DEPTH or not isinstance(kind, str) or kind not in _KINDS:
                return None
            if any(not (_field_name(k, known, sensitive) or (isinstance(k, str) and _INDEX.fullmatch(k))) for k in path):
                return None
            name = '$' + ''.join(k if _INDEX.fullmatch(k) else '.' + k for k in path)
            if name in fields:
                return None
            desc = {'type': kind}
            if kind in ('mapping', 'sequence'):
                if not _is_small_int(row.get('count')):
                    return None
                desc['count'] = row['count']
            elif 'value' in row:
                safe = _safe_value(row['value'], path, contract)
                if safe is not None and (
                    (kind == 'text' and isinstance(safe, str))
                    or (kind == 'number' and type(safe) in (int, float))
                    or (kind == 'boolean' and type(safe) is bool)
                ):
                    desc['value'] = safe
            fields[name] = desc
        result = {'privacy': 'structure_only', 'fields': fields, 'truncated': obj['truncated']}
        if _is_small_int(obj.get('dropped_spans')):
            result['dropped_spans'] = obj['dropped_spans']
        return json.dumps(result, ensure_ascii=True, separators=(',', ':'))
    except (ValueError, TypeError, OverflowError, RecursionError):
        return None


def clean_link_attribute(value, *, span=False):
    if not isinstance(value, str) or len(value) > 80:
        return None
    try:
        raw = json.loads(value)
        return json.dumps(raw) if isinstance(raw, str) and (_SPAN if span else _TRACE).fullmatch(raw) else None
    except (ValueError, TypeError):
        return None


def enabled():
    """Reuse the existing project flag and development privacy boundary."""
    return (os.getenv('APP_ENV', '').strip().lower() == 'development'
            and os.getenv('LANGFUSE_ENABLED', 'false').strip().lower() in ('1', 'true', 'yes', 'on'))


def _client():
    # Use the existing singleton initialized with the export-stage privacy mask.
    from services.observability import get_langfuse_handler
    if get_langfuse_handler() is None:
        return None
    from langfuse import get_client
    return get_client()


def _name(event, task=None, data=None):
    if event == 'api.chat':
        return 'consultation.web', 'chain'
    if event == 'graph.invoke':
        return 'consultation.graph', 'chain'
    if event.startswith('node.') and event[5:] in _NODES:
        node = event[5:]
        if node == 'task_runner':
            agent = task.get('agent') if isinstance(task, Mapping) else None
            return ('agent.' + agent if agent in ('product', 'policy', 'fund') else 'node.task_runner'), 'agent'
        if node == 'supervisor':
            return 'agent.supervisor', 'agent'
        if node == 'final_advice_stage':
            return 'agent.final_advice', 'agent'
        return event, 'guardrail' if node == 'output_guard' else 'span'
    if event.startswith('port.'):
        return _PORTS.get(event[5:])
    if event in ('search.plan', 'search.retrieve', 'search.select'):
        return event, 'retriever' if event == 'search.retrieve' else 'span'
    if event == 'supervisor.step':
        step = data.get('node') if isinstance(data, Mapping) else None
        return ('supervisor.step.' + step if step in _STEPS else 'supervisor.step'), 'span'
    return None


class CloudRun:
    """One request-local hierarchy, explicitly propagated to parallel workers."""
    def __init__(self, client, local_id):
        self.client, self.local_id = client, local_id
        self.lock = Lock()
        self.contexts = {}
        self.count = 0
        self.trace_id = None
        self.root_span_id = None
        self.dropped = 0

    @classmethod
    def create(cls, local_id, source):
        if source not in ('web_chat', 'graph_cli', 'invoke_consultation') or not enabled():
            return None
        try:
            client = _client()
            return cls(client, local_id) if client is not None else None
        except Exception as exc:
            LOG.warning('Consultation Langfuse initialization unavailable: %s', type(exc).__name__)
            return None

    def open(self, event, span_id, parent, before, task=None, *, point=False):
        cm = None
        entered = False
        try:
            name = _name(event, task, before if point else None)
            if name is None:
                return None
            with self.lock:
                context = self.contexts.get(parent) if parent else None
                # Missing parent must not generate a new unrelated trace.
                if (parent and context is None) or self.count >= MAX_SPANS or (not parent and self.count):
                    self.dropped += 1
                    return None
                self.count += 1
            options = {'name': name[0], 'as_type': name[1], 'metadata': {'local_trace_id': self.local_id}}
            if context is not None:
                options['trace_context'] = context
            if not point:
                options['metadata']['local_span_id'] = span_id
                options['metadata']['consultation_input'] = project(before)
            cm = self.client.start_as_current_observation(**options)
            span = cm.__enter__()
            entered = True
            trace_id, sdk_id = span.trace_id, span.id
            if not (_OTEL_TRACE.fullmatch(trace_id) and _OTEL_SPAN.fullmatch(sdk_id)):
                raise ValueError('invalid SDK identifiers')
            with self.lock:
                if self.trace_id is None:
                    self.trace_id = trace_id
                    self.root_span_id = sdk_id
                if self.trace_id != trace_id:
                    raise ValueError('trace context mismatch')
                self.contexts[span_id] = {'trace_id': trace_id, 'parent_span_id': sdk_id}
            return cm, span, None if point else span_id
        except Exception as exc:
            with self.lock:
                self.dropped += 1
            if entered:
                try:
                    cm.__exit__(None, None, None)
                except Exception:
                    pass
            LOG.warning('Consultation Langfuse span unavailable: %s', type(exc).__name__)
            return None

    def complete(self, handle, output, *, failed=False):
        if handle is None:
            return
        cm, span, local_span_id = handle
        try:
            projected = project(output)
            with self.lock:
                if span.id == self.root_span_id:
                    projected['dropped_spans'] = self.dropped
            metadata = {'consultation_output': projected, 'local_trace_id': self.local_id}
            if local_span_id is not None:
                metadata['local_span_id'] = local_span_id
            options = {'metadata': metadata}
            if failed:
                options['level'] = 'ERROR'
            span.update(**options)
        except Exception as exc:
            LOG.warning('Consultation Langfuse update unavailable: %s', type(exc).__name__)
        finally:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                pass

    def event(self, event, parent, data):
        # Supervisor trace_sink is a point observation, not a measured step span.
        from uuid import uuid4
        handle = self.open(event, 'event_' + uuid4().hex, parent, data, point=True)
        self.complete(handle, data)
