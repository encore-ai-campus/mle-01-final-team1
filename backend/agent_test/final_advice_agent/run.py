"""Final Advice only. Reuse report/runner, skip global golden-set bootstrap."""
from __future__ import annotations

import argparse
import os

AGENT = 'final_advice_agent'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('fixture', 'live'), default='fixture')
    parser.add_argument('--judge', dest='judge', action='store_true')
    parser.add_argument('--no-judge', dest='judge', action='store_false')
    parser.set_defaults(judge=None)
    parser.add_argument('--judge-model')
    parser.add_argument('--timeout', type=int, default=180, help='Advice-only budget in seconds')
    parser.add_argument('--case', nargs='+')
    parser.add_argument('--quick', action='store_true')
    parser.add_argument('--failed-only', action='store_true')
    parser.add_argument('--strict-gold', action='store_true', help='Require every case to pass as approved/frozen gold')
    parser.add_argument('--cohort', choices=('baseline_live_61', 'existing_fixture', 'boundary_controls',
                                            'composition_fixture', 'composition_live'))
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--trace-level', choices=('off', 'summary', 'detail'), default='detail')
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    if args.mode == 'fixture' and args.judge:
        parser.error('--judge requires --mode live')
    from ..common.options import Options
    from ..common.runner import execute, select_cases
    if args.cohort:
        selected = select_cases(AGENT, args.mode, ids=args.case, quick=False, failed_only=args.failed_only)
        selected = [c for c in selected if c['expected'].get('evaluation_cohort') == args.cohort]
        if args.quick:
            selected = selected[:3]
        if not selected:
            print('No applicable cases in the selected cohort')
            return 1
        args.case, args.quick, args.failed_only = [c['case_id'] for c in selected], False, False
    if args.list:
        for case in select_cases(AGENT, args.mode, ids=args.case, quick=args.quick, failed_only=args.failed_only):
            print(case['case_id'], case['gold_status'], case['question'])
        return 0
    if args.mode == 'live':
        from ..common.schema import BACKEND
        from dotenv import load_dotenv
        load_dotenv(BACKEND / '.env', override=False)
    # This process is exclusively an evaluation process. Keep optional remote
    # telemetry off even before evaluator imports. No .env file is modified.
    os.environ['LANGFUSE_ENABLED'] = 'false'
    judge = args.mode == 'live' and args.judge is not False
    opts = Options(mode=args.mode, judge=judge, judge_model=args.judge_model,
                   trace_level=args.trace_level, timeout=args.timeout)
    summary = execute((AGENT,), opts, ids=args.case, quick=args.quick, failed_only=args.failed_only)
    from .composition_evaluation import exit_code
    for row in (summary or {}).values():
        print('Diagnostic:', row.get('diagnostic_status_counts', row.get('status_counts', {})))
        print('Grading completion:', (row.get('grading_completion') or {}).get('grading_status_counts', {}))
        if row.get('status_counts', {}).get('review_required'):
            print('Gold approval and grading completion are separate; see grading_completion.')
    code = exit_code(summary, strict_gold=args.strict_gold)
    if code == 2:
        print('Evaluation grading incomplete; inspect pending checks and Judge status.')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
