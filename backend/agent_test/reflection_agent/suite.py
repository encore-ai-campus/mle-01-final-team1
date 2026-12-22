"""Native Reflection suite adapter for standalone and shared evaluation entry points.

Keep the native (non-weighted) case contract, raw checks and metric denominators.
Do not pass the gold to the live model or run any upstream agent.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import os
import re
import sys

from . import run as native
from .evaluator import evaluate

_NATIVE_PAIR = '_reflection_pair'
_OFFLINE = ContextVar('reflection_fixture_network_blocked', default=False)


def _audit(event, args):
    if _OFFLINE.get() and event in {
        'socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname',
        'socket.gethostbyaddr', 'socket.sendto',
    }:
        raise PermissionError('REFLECTION_FIXTURE_NETWORK_BLOCKED')


sys.addaudithook(_audit)


@contextmanager
def evaluation_scope(mode):
    """Restore process-local settings, including after a mixed fixture/live run."""
    previous = os.environ.get('LANGFUSE_ENABLED')
    token = _OFFLINE.set(mode == 'fixture')
    try:
        os.environ['LANGFUSE_ENABLED'] = 'false'
        yield
    finally:
        _OFFLINE.reset(token)
        if previous is None:
            os.environ.pop('LANGFUSE_ENABLED', None)
        else:
            os.environ['LANGFUSE_ENABLED'] = previous


def metric_policy():
    return {'evaluation_contract': native.EVALUATION_CONTRACT,
            'scoring': 'native_findings_and_safety', 'weighted': False,
            'judge_enabled': False, 'gold_hash_scope': 'selected_native_pairs_v1'}


def registered_cases(root):
    pairs, suite_hash, hashes = native.load_suite(root=root)
    return [{**q, **a, 'kind': 'reflection',
             'modes': ['fixture'] if q.get('fixture_only') else ['fixture', 'live'],
             _NATIVE_PAIR: (q, a), '_reflection_suite_hash': suite_hash,
             '_reflection_suite_hashes': hashes}
            for q, a in pairs]


def history_key(run_id):
    """Legacy standalone IDs have a prefix; common runner IDs do not."""
    m = re.search(r'\d{8}T\d{6}_\d{6}Z_[0-9a-f]{6}$', run_id)
    return m.group() if m else run_id


def _digest(value):
    return hashlib.sha256(native.json_text(value).encode()).hexdigest()


def _not_run(q, a, reason):
    row = native.error_row(q, a, RuntimeError())
    return {**row, 'status': 'not_run', 'error_type': reason}


def run_selected(chosen, mode, *, run_id, suite_hash=None, suite_hashes=None,
                 data_version=None, selection_error=None):
    """Execute the same native evaluator for both CLIs; persist all selected IDs.

    Selection, missing configuration and interruptions are not successful runs.
    Only a fully finished suite can satisfy the integrated CLI's success rule.
    """
    if mode not in ('fixture', 'live'):
        raise ValueError('Invalid Reflection mode')
    started = datetime.now(timezone.utc)
    chosen = list(chosen)
    metadata = {'schema_version': native.EVALUATION_CONTRACT,
                'evaluation_contract': native.EVALUATION_CONTRACT,
                'agent': native.AGENT, 'mode': mode, 'run_id': run_id,
                'gold_hash': _digest(chosen), 'gold_hash_scope': 'selected_native_pairs_v1',
                'suite_gold_hash': suite_hash, **(suite_hashes or {}),
                'metrics_hash': _digest(metric_policy()), 'metric_policy': metric_policy(),
                'gold_status_counts': dict(Counter(a['gold_status'] for _, a in chosen)),
                'model': None, 'judge_enabled': False, 'judge_model': None,
                'data_version_attestation': data_version,
                'planned_cases': len(chosen), 'selected_case_ids': [q['case_id'] for q, _ in chosen],
                'case_ids': [q['case_id'] for q, _ in chosen], 'started_at': started.isoformat(),
                'source': native.source_identity(), 'trace_level': 'native_result_only',
                'timeout_seconds': None, 'status': 'running'}
    metadata['commit'] = metadata['source'].get('commit')
    results = []
    if selection_error:
        metadata.update(status='selection_error', error_type=selection_error)
    elif not chosen:
        metadata['status'] = 'no_cases'
    else:
        with evaluation_scope(mode):
            try:
                from agent.node_agents.reflection.contracts import Settings
                settings = Settings('active', 'fixture') if mode == 'fixture' else Settings.for_runtime()
                metadata['timeout_seconds'] = settings.timeout
                if mode == 'live':
                    metadata['model'] = settings.model or None
                    if not settings.model or not os.getenv('OPENAI_API_KEY', '').strip():
                        metadata.update(status='configuration_error', error_type='MODEL_NOT_CONFIGURED')
                        print('Reflection: existing model/API key not configured; no API calls.', flush=True)
                if metadata['status'] == 'running':
                    for i, (q, a) in enumerate(chosen, 1):
                        try:
                            row = evaluate(q, a, mode=mode, settings=settings)
                        except Exception as exc:
                            row = native.error_row(q, a, exc)
                        results.append(row)
                        actual = row['actual']
                        print(f"[{i:02d}/{len(chosen):02d}] {q['case_id']} {row['status']} | "
                              f"{actual.get('decision', '-')} / {actual.get('execution', '-')} | "
                              f"{row['elapsed_ms']}ms", flush=True)
                    metadata['status'] = 'finished'
            except KeyboardInterrupt:
                metadata['status'] = 'interrupted'
            except Exception as exc:
                metadata.update(status='runner_error', error_type=type(exc).__name__)
    recorded = {r['case_id'] for r in results}
    results.extend(_not_run(q, a, metadata.get('error_type', metadata['status']))
                   for q, a in chosen if q['case_id'] not in recorded)
    metadata['finished_at'] = datetime.now(timezone.utc).isoformat()
    metadata['source_end'] = native.source_identity()
    keys = ('source_sha256', 'service_source_sha256')
    before, after = metadata['source'], metadata['source_end']
    metadata['source_changed_during_run'] = (any(before[k] != after[k] for k in keys)
        if all(before.get(k) and after.get(k) for k in keys) else None)
    metrics = native.summarize(results, mode)
    return results, metrics, metadata


def shared_summary(metrics, metadata):
    """Common run index view; never invent weighted scores or official KPIs."""
    total = metadata['planned_cases']
    statuses = metrics['status_counts']
    latency = metrics['latency_all']
    def seconds(key):
        value = latency[key]
        return value / 1000 if value is not None else None
    usage = metrics['usage']['total_tokens']
    observed = metrics['call_counts_measured_cases']
    return {**metrics, 'agent': native.AGENT, 'run_status': metadata['status'],
            'planned_cases': total, 'recorded_cases': metrics['cases'],
            'planned_approved_or_frozen': 0, 'graded_cases': 0,
            'pass_rate_planned': None, 'grading_coverage': None,
            'mean_score_measured_only': None,
            'execution_coverage': native.ratio(metrics['cases'] - statuses.get('not_run', 0)
                - statuses.get('execution_error', 0), total),
            'critical_errors': metrics['safety']['cases_with_invariant_failure'],
            'latency_seconds': {'mean': seconds('mean_ms'), 'p95': seconds('p95_ms'),
                                'n': latency['measured_cases']},
            'llm_calls': {'sum': metrics['budgeted_transport_calls'], 'n': observed}
                if metadata['mode'] == 'live' and observed else None,
            'total_tokens': {'sum': usage['observed_sum'], 'n': usage['measured_cases']}
                if metadata['mode'] == 'live' and usage['measured_cases'] else None,
            'judge_calls': None, 'judge_total_tokens': None,
            'trace': {'status': 'native_result_only'},
            'observed_metrics_note': 'Reflection diagnostic native metrics; not a weighted or official common KPI.'}


def run_registered(out, cases, opts, *, run_id, selection_error=None):
    chosen = [c[_NATIVE_PAIR] for c in cases]
    first = cases[0] if cases else {}
    results, metrics, meta = run_selected(chosen, opts.mode, run_id=run_id,
        suite_hash=first.get('_reflection_suite_hash'), suite_hashes=first.get('_reflection_suite_hashes'),
        data_version=opts.data_version, selection_error=selection_error)
    summary = shared_summary(metrics, meta)
    # Keep authoritative native fields, add the common index fields for history.
    native.write_results(out, results, summary, meta)
    return summary


def compare_native(new_metrics, new_meta, old_metrics, old_meta):
    """Only compare like-for-like native runs; older metadata lacked selected hash."""
    required = ('gold_hash', 'metrics_hash', 'evaluation_contract', 'gold_hash_scope',
                'mode', 'selected_case_ids', 'timeout_seconds')
    same = (all(k in new_meta and k in old_meta and new_meta[k] == old_meta[k] for k in required)
            and new_meta.get('gold_hash_scope') == 'selected_native_pairs_v1'
            and new_meta.get('status') == old_meta.get('status') == 'finished'
            and not any(m.get('source_changed_during_run') is True for m in (new_meta, old_meta))
            and all(new_meta.get(k) == old_meta.get(k) for k in ('model', 'judge_enabled', 'data_version_attestation')))
    def metrics(m):
        s = m['semantic']
        return {'case_pass_rate': (m['pass_rate'], m['cases']),
                'precision': (s['precision'], s['tp'] + s['fp']),
                'recall': (s['recall'], s['tp'] + s['fn']),
                'f1': (s['f1'], 2*s['tp'] + s['fp'] + s['fn']),
                'false_advisory_case_rate': (s['false_advisory_case_rate'], s['false_advisory_denominator']),
                'review_completion_rate': (s['review_completion_rate'], s['required_review_cases']),
                'negative_required_review_unassessed_rate': (s['negative_required_review_unassessed_rate'], s['required_negative_review_cases']),
                'simple_zero_call_rate': (s['simple_zero_call_rate'], s['simple_cases'])}
    deltas = {}; excluded = {}
    if same:
        a, b = metrics(new_metrics), metrics(old_metrics)
        for name, (value, n) in a.items():
            old, old_n = b[name]
            if value is not None and old is not None and n == old_n and n > 0:
                deltas[name] = {'old': old, 'new': value, 'delta': value-old, 'n': n}
            else:
                excluded[name] = {'old': old, 'new': value, 'old_n': old_n, 'new_n': n}
    return {'agent': native.AGENT, 'old': old_meta['run_id'], 'new': new_meta['run_id'],
            'comparable': same, 'metric_deltas': deltas, 'excluded_denominators': excluded,
            'note': 'Native diagnostic metrics only. Equal selected gold, policy, model, mode and measured denominator required. Legacy metadata is not silently compared.'}
