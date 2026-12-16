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
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--trace-level', choices=('off', 'summary', 'detail'), default='detail')
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    if args.mode == 'fixture' and args.judge:
        parser.error('--judge requires --mode live')
    from ..common.options import Options
    from ..common.runner import execute, select_cases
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
    return 0 if summary and all(s.get('run_status') == 'finished' and s.get('planned_cases', 0) > 0
                                and s.get('status_counts', {}).get('passed', 0) == s['planned_cases']
                                for s in summary.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
