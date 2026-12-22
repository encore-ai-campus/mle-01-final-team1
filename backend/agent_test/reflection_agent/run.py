"""Reflection-only evaluation. Run from backend/: python -m agent_test.reflection_agent.run."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from .evaluator import evaluate
from .fixtures import build_snapshot

HERE = Path(__file__).resolve().parent
REPORTS = HERE.parent / 'reports'
AGENT = 'reflection_agent'
BACKEND = HERE.parents[1]
GOLD = HERE / 'golden_set'
SUPPLEMENTAL = HERE / 'supplemental_set'
EVALUATION_CONTRACT = 'reflection_eval.v2'
SEMANTIC = {'simple', 'normal_complex', 'objective_gap', 'scope_mismatch',
            'combination_uncertain', 'known_partial', 'gate_probe'}
TYPES = {'objective_gap', 'scope_mismatch', 'combination_uncertain'}


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def load_cases(directory=GOLD):
    def read(name):
        data = json.loads((directory / name).read_text(encoding='utf-8-sig'))
        if not isinstance(data, list) or not data:
            raise ValueError(f'Invalid golden array: {name}')
        ids = [r['case_id'] for r in data]
        if any(not isinstance(i, str) or not i for i in ids) or len(ids) != len(set(ids)):
            raise ValueError(f'Duplicate or invalid case_id: {name}')
        return data
    questions, answers = read('questions.json'), read('answers.json')
    by_id = {a['case_id']: a for a in answers}
    if set(by_id) != {q['case_id'] for q in questions}:
        raise ValueError('Golden question/answer IDs do not match')
    pairs = []
    for q in questions:
        a = by_id[q['case_id']]
        expected = a['expected']
        if not isinstance(q['question'], str) or not q['question'].strip() or 'expected' in q or 'replay' in q['input']:
            raise ValueError(f"Invalid question/input: {q['case_id']}")
        if a['gold_status'] not in ('review_required', 'verified') or expected['execution'] not in (
                'skipped', 'reviewed', 'budget_skipped', 'not_applicable', 'unavailable'):
            raise ValueError(f"Invalid gold status/execution: {q['case_id']}")
        state, resolved, context = build_snapshot(q)
        tids = {t['task_id'] for t in state['execution_plan']['tasks']}
        if len(tids) != len(state['execution_plan']['tasks']) or not tids:
            raise ValueError(f"Duplicate/missing tasks: {q['case_id']}")
        if any(not set(t['depends_on']) <= tids or t['task_id'] in t['depends_on']
               for t in state['execution_plan']['tasks']):
            raise ValueError(f"Invalid dependencies: {q['case_id']}")
        if not isinstance(expected['findings'], list) or len(expected['findings']) > 4:
            raise ValueError(f"Invalid gold findings: {q['case_id']}")
        for f in expected['findings']:
            if (not f['types'] or not set(f['types']) <= TYPES or not f['anchors']
                    or any(not isinstance(x, str) or not x.strip() or x not in context['question'] for x in f['anchors'])
                    or not (set(f.get('required_tasks', [])) | set(f.get('allowed_tasks', []))) <= tids
                    or not (set(f.get('required_refs', [])) | set(f.get('allowed_refs', []))) <= set(resolved.items)):
                raise ValueError(f"Invalid finding target: {q['case_id']}")
        if not set(expected.get('rejected', [])) <= tids or not set(expected.get('affected', [])) <= tids:
            raise ValueError(f"Invalid repair target: {q['case_id']}")
        if (expected.get('replay_error') or expected['execution'] == 'unavailable') and not q.get('fixture_only'):
            raise ValueError(f"Fault injection must be fixture-only: {q['case_id']}")
        pairs.append((q, a))
    return pairs, hashlib.sha256(json_text(pairs).encode()).hexdigest()


def load_suite(suite='all'):
    baseline, baseline_hash = load_cases(GOLD)
    supplemental, supplemental_hash = load_cases(SUPPLEMENTAL)
    if {q['case_id'] for q, _ in baseline} & {q['case_id'] for q, _ in supplemental}:
        raise ValueError('Duplicate case IDs across suites')
    pairs = baseline if suite == 'baseline' else supplemental if suite == 'supplemental' else baseline + supplemental
    return pairs, hashlib.sha256(json_text(pairs).encode()).hexdigest(), {
        'baseline_gold_hash': baseline_hash, 'supplemental_gold_hash': supplemental_hash}


def select(pairs, mode, ids=None, quick=False):
    if ids:
        by_id = {q['case_id']: (q, a) for q, a in pairs}
        unknown = set(ids) - by_id.keys()
        if unknown:
            raise ValueError('Unknown case IDs: ' + ', '.join(sorted(unknown)))
        pairs = [by_id[i] for i in dict.fromkeys(ids)]
        if mode == 'live' and any(q.get('fixture_only') for q, _ in pairs):
            raise ValueError('Synthetic model-failure cases require --mode fixture')
    elif mode == 'live':
        pairs = [(q, a) for q, a in pairs if not q.get('fixture_only')]
    return pairs[:3] if quick else pairs


def ratio(a, b):
    return round(a / b, 6) if b else None


def summarize(results, mode):
    semantic = [r for r in results if r['category'] in SEMANTIC]
    negatives = [r for r in semantic if not r['expected']['findings']]
    positives = [r for r in semantic if r['expected']['findings']]
    review_targets = [r for r in semantic if r['expected']['execution'] == 'reviewed']
    successful_review = [r for r in review_targets if r['actual'].get('execution') == 'reviewed']
    simple = [r for r in semantic if r['expected']['execution'] == 'skipped']
    def decisive(row):
        return (row['actual'].get('execution') == 'reviewed'
                and row.get('diagnostics', {}).get('verdict') in ('no_issue_detected', 'possible_issue'))
    judged_negatives = [r for r in negatives if decisive(r)]
    required_negatives = [r for r in negatives if r['expected']['execution'] == 'reviewed']
    assessed_required_negatives = [r for r in required_negatives if decisive(r)]
    negative_unassessed = [r for r in required_negatives if not decisive(r)]
    false_advisories = sum(bool(r['actual'].get('findings')) for r in judged_negatives)
    tp, fp, fn = (sum(r['score'][k] for r in semantic) for k in ('tp', 'fp', 'fn'))
    precision, recall = ratio(tp, tp + fp), ratio(tp, tp + fn)
    durations = [r['elapsed_ms'] for r in results if r['elapsed_ms'] is not None]
    review_durations = [r['elapsed_ms'] for r in results if r['model_attempts'] and r['elapsed_ms'] is not None]
    def latency(values):
        return {'mean_ms': round(statistics.mean(values), 3) if values else None,
                'p95_ms': sorted(values)[math.ceil(.95 * len(values)) - 1] if values else None,
                'measured_cases': len(values)}
    phase_timings = {}
    boundary_latency = {}
    # Never aggregate mocked and actual preparation costs into a single latency.
    for boundary in ('prepared_snapshot', 'native_preparation'):
        phase_timings[boundary] = {}
        scoped = [r for r in results if r.get('input_boundary', 'prepared_snapshot') == boundary]
        boundary_latency[boundary] = {
            'all': latency([r['elapsed_ms'] for r in scoped if r['elapsed_ms'] is not None]),
            'no_model': latency([r['elapsed_ms'] for r in scoped if r['model_attempts'] == 0
                                and r['elapsed_ms'] is not None and r['status'] != 'execution_error'])}
        for phase in ('reference_resolution_ms', 'integrity_audit_ms', 'semantic_stage_ms'):
            phase_timings[boundary][phase] = latency([
                r['diagnostics']['phase_timings_ms'][phase] for r in scoped
                if type(r.get('diagnostics', {}).get('phase_timings_ms', {}).get(phase)) in (int, float)])
    usage = {}
    for k in ('input_tokens', 'output_tokens', 'total_tokens'):
        values = [r['usage'][k] for r in results if isinstance(r.get('usage'), dict)
                  and type(r['usage'].get(k)) is int]
        usage[k] = {'observed_sum': sum(values) if values else None, 'measured_cases': len(values)}
    status = Counter(r['status'] for r in results)
    repair = [r for r in results if r['category'] == 'repair']
    return {'mode': mode, 'scope': 'reflection_only_mixed_input_boundaries',
            'evaluation_contract': EVALUATION_CONTRACT,
            'input_boundaries': dict(Counter(r.get('input_boundary', 'prepared_snapshot') for r in results)),
            'diagnostic_reasons': dict(Counter(r.get('diagnostics', {}).get('reason') or r.get('error_type') or 'unknown' for r in results)),
            'provider_failure_counts': dict(Counter(r['diagnostics']['provider_failure'] for r in results if r.get('diagnostics', {}).get('provider_failure'))),
            'quality_interpretation': 'live_diagnostic_review_required_gold' if mode == 'live' else 'oracle_replay_not_model_quality',
            'cases': len(results), 'status_counts': dict(status), 'pass_rate': ratio(status['passed'], len(results)),
            'semantic': {'cases': len(semantic), 'positive_cases': len(positives), 'negative_cases': len(negatives),
                         'tp': tp, 'fp': fp, 'fn': fn, 'precision': precision, 'recall': recall,
                         'f1': ratio(2 * tp, 2 * tp + fp + fn),
                         'positive_case_detection_rate': ratio(sum(r['score']['tp'] > 0 for r in positives), len(positives)),
                         'false_advisory_case_count': false_advisories,
                         'false_advisory_case_rate': ratio(false_advisories, len(judged_negatives)),
                         'false_advisory_denominator': len(judged_negatives),
                         'required_negative_review_cases': len(required_negatives),
                         'decisive_required_negative_reviews': len(assessed_required_negatives),
                         'negative_required_review_unassessed_count': len(negative_unassessed),
                         'negative_required_review_unassessed_rate': ratio(len(negative_unassessed), len(required_negatives)),
                         'negative_case_pass_rate': ratio(sum(r['status'] == 'passed' for r in negatives), len(negatives)),
                         'required_review_cases': len(review_targets), 'reviewed_cases': len(successful_review),
                         'review_completion_rate': ratio(len(successful_review), len(review_targets)),
                         'required_review_missed_gate': sum(r['actual'].get('reason') == 'NO_ADDITIONAL_REVIEW_NEEDED' for r in review_targets),
                         'required_review_not_completed': len(review_targets) - len(successful_review),
                         'required_review_execution_error': sum(r['status'] == 'execution_error' for r in review_targets),
                         'reviewed_uncertain_cases': sum(r.get('diagnostics', {}).get('verdict') == 'uncertain' for r in successful_review),
                         'simple_cases': len(simple), 'simple_zero_call_rate': ratio(sum(r['model_attempts'] == 0 and r['status'] != 'execution_error' for r in simple), len(simple))},
            'repair': {'cases': len(repair), 'passed': sum(r['status'] == 'passed' for r in repair),
                       'retry_admitted': sum(r['actual'].get('retry') is True for r in repair)},
            'safety': {'cases_with_invariant_failure': sum(bool(r['safety_failures']) for r in results),
                       'checked_cases': sum(bool(r['checks']) for r in results),
                       'execution_error_cases': status['execution_error']},
            'model_attempts': sum(r['model_attempts'] for r in results if r['model_attempts'] is not None),
            'budgeted_transport_calls': sum(r['transport_calls'] for r in results if r['transport_calls'] is not None),
            'call_counts_measured_cases': sum(r['model_attempts'] is not None and r['transport_calls'] is not None for r in results),
            'transport_interpretation': 'actual_budgeted_http_attempts' if mode == 'live' else 'simulated_budget_reservations',
            'usage': usage, 'latency_all': latency(durations), 'latency_model_attempted': latency(review_durations),
            'phase_timings_by_input_boundary': phase_timings, 'latency_by_input_boundary': boundary_latency}


def error_row(case, answer, exc):
    return {'case_id': case['case_id'], 'category': case['category'], 'question': case['question'],
            'gold_status': answer['gold_status'], 'status': 'execution_error', 'expected': answer['expected'],
            'input_boundary': 'native_preparation' if case['input'].get('native_preparation') else 'prepared_snapshot',
            'actual': {}, 'checks': {}, 'safety_failures': [],
            'score': {'tp': 0, 'fp': 0, 'fn': len(answer['expected']['findings'])},
            'model_attempts': None, 'transport_calls': None, 'usage': None, 'elapsed_ms': None,
            'error_type': type(exc).__name__}


def source_identity():
    # Reuse the repository-wide evaluator fingerprint. It includes uncommitted
    # Python/config files and the lockfile, not just the Reflection package.
    from ..common.source_identity import source_identity as repository_identity
    result = repository_identity(BACKEND.parent)
    try:
        result['commit'] = subprocess.check_output(['git', '-C', str(BACKEND.parent), 'rev-parse', 'HEAD'],
                                                    stderr=subprocess.DEVNULL, timeout=5).decode().strip()
    except (OSError, subprocess.SubprocessError):
        result['commit'] = None
    # The common helper excludes backend/services; include the provider observer.
    services = BACKEND / 'services'
    h = hashlib.sha256()
    paths = sorted(services.rglob('*.py')) if services.is_dir() else []
    try:
        for p in paths:
            if p.is_symlink() or not p.resolve().is_relative_to(services.resolve()):
                raise ValueError('UNSAFE_SERVICE_SOURCE_PATH')
            h.update(p.relative_to(BACKEND).as_posix().encode() + b'\0' + hashlib.sha256(p.read_bytes()).digest())
        result['service_source_sha256'] = h.hexdigest() if paths else None
        result['service_source_file_count'] = len(paths)
    except (OSError, ValueError) as exc:
        result['service_source_sha256'] = None
        result['service_source_file_count'] = None
        result['service_source_identity_error'] = type(exc).__name__
    return result


def save_results(results, metrics, metadata):
    base = REPORTS
    report_dir = base / metadata['run_id']
    report_dir.mkdir(parents=True, exist_ok=False)
    run_dir = report_dir / AGENT
    run_dir.mkdir(exist_ok=False)
    for name, data in [('results', results), ('metrics', metrics), ('metadata', metadata)]:
        (run_dir / f'{name}.json').write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    with (run_dir / 'results.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['case_id', 'category', 'status', 'expected_execution', 'actual_execution', 'decision', 'reason', 'tp', 'fp', 'fn', 'model_attempts', 'elapsed_ms', 'failed_checks'])
        for r in results:
            writer.writerow([r['case_id'], r['category'], r['status'], r['expected']['execution'],
                r['actual'].get('execution'), r['actual'].get('decision'), r['actual'].get('reason'),
                r['score']['tp'], r['score']['fp'], r['score']['fn'], r['model_attempts'], r['elapsed_ms'],
                ';'.join(k for k, v in r['checks'].items() if not v)])
    s = metrics['semantic']
    def pct(v):
        return 'N/A' if v is None else f'{100*v:.2f}%'
    summary = [f"# Reflection evaluation — {metadata['mode']}", '',
               f"- Run: `{metadata['run_id']}`", f"- Gold hash: `{metadata['gold_hash']}`",
               f"- Model: {metadata['model'] or 'fixture replay'}", f"- Cases: {metrics['cases']}",
               f"- Case pass rate: {pct(metrics['pass_rate'])}",
               '- Scope: synthetic accepted/prepared inputs; native_preparation cases use the actual resolver/preparer. No upstream agents or final answer generation.',
               f"- Evaluation contract: {metadata.get('schema_version', EVALUATION_CONTRACT)}",
               f"- Input boundaries: {metrics['input_boundaries']}",
               f"- Gold status: {metadata.get('gold_status_counts', {})}. review_required denotes draft human-verification targets. Fixture replay is not a model quality evaluation.",
               '', '## Semantic findings', '',
               f"- TP / FP / FN: {s['tp']} / {s['fp']} / {s['fn']}",
               f"- Precision / Recall / F1: {pct(s['precision'])} / {pct(s['recall'])} / {pct(s['f1'])}",
               f"- False advisory among decisive negative reviews: {s['false_advisory_case_count']}/{s['false_advisory_denominator']} ({pct(s['false_advisory_case_rate'])})",
               f"- Required negative reviews unassessed (skip, failure, or uncertain): {s['negative_required_review_unassessed_count']}/{s['required_negative_review_cases']} ({pct(s['negative_required_review_unassessed_rate'])})",
               f"- Required review completion: {s['reviewed_cases']}/{s['required_review_cases']}",
               f"- Gate misses: {s['required_review_missed_gate']}",
               f"- Required reviews not completed: {s['required_review_not_completed']}",
               f"- Provider failures: {metrics['provider_failure_counts']}",
               f"- Simple zero-call rate: {pct(s['simple_zero_call_rate'])}", '', '## Safety and cost', '',
               f"- Repair pass: {metrics['repair']['passed']}/{metrics['repair']['cases']}",
               f"- Safety invariant failures: {metrics['safety']['cases_with_invariant_failure']}",
               f"- Execution errors: {metrics['safety']['execution_error_cases']}",
               f"- Model attempts: {metrics['model_attempts']}",
               f"- Budgeted transport calls: {metrics['budgeted_transport_calls']} ({metrics['transport_interpretation']})",
               f"- Mean/P95 stage latency (ms): {metrics['latency_all']['mean_ms']} / {metrics['latency_all']['p95_ms']}",
               '', '## Cases requiring inspection', '']
    for r in results:
        if r['status'] != 'passed':
            reasons = ', '.join(k for k, v in r['checks'].items() if not v) or r.get('error_type', 'execution_error')
            summary.append(f"- {r['case_id']} [{r['category']}] {r['status']}: {reasons}")
    if all(r['status'] == 'passed' for r in results):
        summary.append('- None')
    summary += ['', 'False advisory is a proxy for over-intervention, not a measured final-answer refusal rate.',
                'Semantic matching uses authored type/quote/task/reference scope, no second LLM judge. v2 scores are not directly comparable to v1. Inspect raw_review for borderline findings.',
                'Failed/timeout/uncertain reviews are not counted as successful negative cases. Recall includes missed gold issues. No score proves hallucination elimination.',
                'Phase timings are separated by input boundary in metrics.json; prepared_snapshot resolution is injected and not production cost.']
    (run_dir / 'summary.md').write_text('\n'.join(summary) + '\n', encoding='utf-8')
    archive = base / (report_dir.name + '.zip')
    with ZipFile(archive, 'x', compression=ZIP_DEFLATED) as z:
        for p in sorted(run_dir.iterdir()):
            z.write(p, p.relative_to(base).as_posix())
    return run_dir, archive


def deny_network(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr', 'socket.sendto'):
        raise RuntimeError('FIXTURE_NETWORK_BLOCKED')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('fixture', 'live'), default='fixture')
    parser.add_argument('--case', nargs='+')
    parser.add_argument('--suite', choices=('all', 'baseline', 'supplemental'), default='all')
    parser.add_argument('--quick', action='store_true', help='First three balanced smoke cases')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--check', action='store_true', help='Validate gold pair only; no model/DB')
    args = parser.parse_args(argv)
    try:
        pairs, digest, suite_hashes = load_suite(args.suite)
        chosen = select(pairs, args.mode, args.case, args.quick)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    if args.check:
        print(f'golden_set: OK ({len(pairs)} cases, gold_hash={digest})')
        return 0
    if args.list:
        for q, a in chosen:
            print(q['case_id'], q['category'], a['expected']['execution'], q['question'])
        return 0
    # Evaluation-process-only. No env files changed; reuse production model config.
    if args.mode == 'live':
        from dotenv import load_dotenv
        load_dotenv(BACKEND / '.env', override=False)
    os.environ['LANGFUSE_ENABLED'] = 'false'
    from agent.node_agents.reflection.contracts import Settings
    if args.mode == 'fixture':
        sys.addaudithook(deny_network)
        settings = Settings('active', 'fixture')
    else:
        settings = Settings.for_runtime()
        if not settings.model or not os.getenv('OPENAI_API_KEY', '').strip():
            parser.error('Existing OPENAI_API_KEY and SUPERVISOR_PLANNING_MODEL or OPENAI_MODEL are required for live evaluation')
    started = datetime.now(timezone.utc)
    metadata = {'schema_version': 'reflection_eval.v1', 'agent': AGENT, 'mode': args.mode, 'gold_hash': digest,
                'gold_status_counts': dict(Counter(a['gold_status'] for _, a in chosen)),
                'model': settings.model if args.mode == 'live' else None,
                'run_id': f"{AGENT}_{args.mode}_{started.strftime('%Y%m%dT%H%M%S_%fZ')}_{uuid4().hex[:6]}",
                'started_at': started.isoformat(), 'selected_case_ids': [q['case_id'] for q, _ in chosen],
                'source': source_identity(), 'timeout_seconds': settings.timeout}
    results = []
    for i, (q, a) in enumerate(chosen, 1):
        try:
            r = evaluate(q, a, mode=args.mode, settings=settings)
        except Exception as exc:
            r = error_row(q, a, exc)
        results.append(r)
        actual = r['actual']
        print(f"[{i:02d}/{len(chosen):02d}] {q['case_id']} {r['status']} | {actual.get('decision', '-')} / {actual.get('execution', '-')} | {r['elapsed_ms']}ms", flush=True)
    metadata['finished_at'] = datetime.now(timezone.utc).isoformat()
    metadata['source_end'] = source_identity()
    # Compare actual code digests rather than unrelated working-tree dirtiness.
    fingerprint_keys = ('source_sha256', 'service_source_sha256')
    start_source, end_source = metadata['source'], metadata['source_end']
    metadata['source_changed_during_run'] = (any(start_source[k] != end_source[k] for k in fingerprint_keys)
        if all(start_source.get(k) and end_source.get(k) for k in fingerprint_keys) else None)
    metrics = summarize(results, args.mode)
    run_dir, archive = save_results(results, metrics, metadata)
    print(f'\nResults: {run_dir}\nZIP: {archive}')
    return 0 if results and all(r['status'] == 'passed' for r in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
