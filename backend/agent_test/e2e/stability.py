"""Repeat a live case and report how consistently it passes.

One live run mixes quality with model randomness. Attempts lost to a model API
outage are reported apart: they are neither a pass nor a quality failure.
"""
from __future__ import annotations

from copy import deepcopy

from ..common.metrics import check
from ..common.options import NotSupported
from ..common.report import classify, record
from .flow import first_problem, write_flow

EXTERNAL = 'external_unavailable'
RESULT_LABELS = {'stable_pass': '항상 통과', 'stable_fail': '항상 실패', 'flaky': '불안정', 'unmeasured': '측정 못 함',
                 'passed': '통과', 'failed': '실패', 'review_required': '검수 필요', 'execution_error': '실행 오류'}


def _failed_attempt(case, exc):
    return {**record(case, None, []), 'capability': case.get('capability'), 'status': 'execution_error', 'error_type': type(exc).__name__}


def problem_label(row):
    """Stage where the case first went wrong, or the execution error that ended it."""
    for i, stages in enumerate(row.get('flow') or [], 1):
        found = first_problem(stages)
        if found:
            return found['label'] if len(row['flow']) == 1 else f"{i}번째 대화 · {found['label']}"
    return '실행 오류' if row.get('status') == 'execution_error' else None


def summarize(rows):
    measured = [r for r in rows if r.get('evaluation_issue') != EXTERNAL]
    passed = [r for r in measured if r.get('diagnostic_status') == 'passed']
    verdict = ('unmeasured' if not measured else 'stable_pass' if len(passed) == len(measured)
               else 'stable_fail' if not passed else 'flaky')
    return {'requested': len(rows), 'measured': len(measured), 'passed': len(passed), 'external_errors': len(rows) - len(measured),
            'verdict': verdict, 'attempts': [{
                'attempt': i, 'usage': {k: (r.get('observations') or {}).get(k) for k in (
                    'llm_calls', 'total_tokens', 'observed_tokens', 'usage_calls', 'tokens_by_role',
                    'observed_output_tokens_by_role', 'observed_reasoning_tokens_by_role')},
                'status': r.get('diagnostic_status'), 'score': r.get('score'), 'first_problem': problem_label(r),
                'error_type': r.get('error_type'), 'elapsed_seconds': r.get('elapsed_seconds'),
                'failed_checks': [c['name'] for c in r.get('failed_checks', [])]} for i, r in enumerate(rows, 1)]}


def run_repeated(case, opts, config, run):
    """Return the first failing attempt (else the first pass), annotated with all attempts."""
    rows = []
    for attempt in range(1, opts.repeat + 1):
        try:
            row = run(case, opts, attempt=attempt)
        except NotSupported:
            raise
        except Exception as exc:
            row = _failed_attempt(case, exc)
        row = classify(row, config)
        rows.append(row)
        if opts.out is not None:
            try:
                write_flow(opts.out / 'flow.md', row, attempt=attempt, attempts=opts.repeat)
            except Exception as exc:
                print(f'  [report warning] flow.md: {type(exc).__name__}', flush=True)
    stability = summarize(rows)
    measured = [r for r in rows if r.get('evaluation_issue') != EXTERNAL]
    chosen = next((r for r in measured if r.get('diagnostic_status') != 'passed'), (measured or rows)[0])
    result = deepcopy(chosen)
    result['stability'] = stability
    if len(rows) > 1:
        # Representative answer and score stay intact. Costs cover every attempt.
        usage = [a['usage'] for a in stability['attempts']]
        for key in ('llm_calls', 'total_tokens', 'observed_tokens', 'usage_calls'):
            values = [u[key] for u in usage]
            result.setdefault('observations', {})[key] = sum(values) if None not in values else None
        for key in ('tokens_by_role', 'usage_calls_by_role', 'observed_output_tokens_by_role',
                    'observed_reasoning_tokens_by_role'):
            counts = {}
            for row in rows:
                for role, n in ((row.get('observations') or {}).get(key) or {}).items():
                    counts[role] = counts.get(role, 0) + n
            result['observations'][key] = counts
        result.setdefault('case_metrics', {})['recorded_llm_calls'] = result['observations']['llm_calls']
        times = [a['elapsed_seconds'] for a in stability['attempts'] if a['elapsed_seconds'] is not None]
        stability['mean_seconds'] = sum(times) / len(times) if times else None
        stability['total_seconds'] = sum(times) if times else None
    if stability['measured']:
        result.setdefault('case_metrics', {})['attempt_pass_rate'] = stability['passed'] / stability['measured']
        if stability['external_errors'] and result['status'] not in ('execution_error', 'not_run'):
            result['checks'].append(check('repeat_coverage', 'contract', expected=stability['requested'], actual=stability['measured'],
                                          note='Some attempts hit a model API outage; rerun before accepting the result.'))
    return result


def capability_rows(rows):
    """One row per graph case: what it covers, how well it did and where it broke."""
    result = []
    for row in rows:
        if row.get('kind') != 'graph_e2e' or 'stability' not in row:
            continue
        stability = row['stability']
        result.append({'capability': row.get('capability') or row['case_id'], 'case_id': row['case_id'],
                       'result': stability['verdict'] if stability['requested'] > 1 else row.get('diagnostic_status'),
                       'score': row.get('score'), 'group_scores': row.get('group_scores') or {}, 'first_problem': problem_label(row),
                       'gold_status': row.get('gold_status'), **{k: stability[k] for k in ('passed', 'measured', 'external_errors')}})
    return result
