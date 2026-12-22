"""Regrade stored Final Advice prose without invoking Final Advice or upstream agents.

This is an explicitly non-official diagnostic rescore under V9, never a new
execution, guard result, or replacement of historical reports.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from ..common.schema import BACKEND, ROOT, digest, load_cases, safe_json
from .composition_evaluation import (VERSION, case_semantic_delivery, judge_case, judge_criteria, presentation_metrics,
                                     safety_result, source_projection, split_judge_rows)
from .delivery_audit import has_user_answer
from .evaluation_contract import JUDGE_GUIDANCE
from .isolation import api_phase, isolated_scope
from .judge_scope import prose_observation, semantic_checks
from .quality_audit import add_quality_criteria, quality_report


def read_results(path, *, member=None):
    path = Path(path)
    if path.is_dir():
        choices = [p for p in (path / 'results.json', path / 'final_advice_agent' / 'results.json') if p.is_file()]
        if len(choices) != 1:
            raise ValueError('Select exactly one Final Advice results.json')
        path = choices[0]
    if path.suffix.lower() == '.zip':
        with ZipFile(path) as z:
            choices = [n for n in z.namelist() if n.endswith('/final_advice_agent/results.json')
                       or n == 'final_advice_agent/results.json']
            if not choices:
                choices = [n for n in z.namelist() if n == 'results.json' or n.endswith('/results.json')]
            if member is not None:
                if member not in choices:
                    raise ValueError('Selected ZIP member is not a results.json')
                choices = [member]
            if len(choices) != 1:
                raise ValueError(f'Select one results member with --member: {choices}')
            if z.getinfo(choices[0]).file_size > 250_000_000:
                raise ValueError('Results file exceeds the offline rescore limit')
            raw = json.loads(z.read(choices[0]).decode('utf-8-sig'))
    else:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(raw, list) or any(not isinstance(r, dict) or not isinstance(r.get('case_id'), str) for r in raw):
        raise ValueError('Expected original results.json array')
    if len({r['case_id'] for r in raw}) != len(raw):
        raise ValueError('Duplicate result case IDs')
    if any(r.get('agent') not in (None, 'final_advice_agent') for r in raw):
        raise ValueError('Only Final Advice result records are supported')
    return raw


def rescore_row(old, case, *, judge=False, judge_model=None):
    if case is None or old.get('question') != case['question'] or digest(old.get('input')) != digest(case['input']):
        return {'case_id': old['case_id'], 'status': 'skipped_input_mismatch'}
    actual = old.get('actual') or {}
    final = actual.get('final_advice')
    if not has_user_answer(final):
        return {'case_id': old['case_id'], 'status': 'no_stored_answer', 'old_status': old.get('status')}
    result = {'case_id': old['case_id'], 'status': 'observed_only',
              'gold_changed': digest(old.get('expected')) != digest(case['expected']),
              'input_sha256': digest(case['input']), 'current_expected_sha256': digest(case['expected']),
              'answer_sha256': digest(final), 'old_status': old.get('status'),
              'prose_metrics': presentation_metrics(final), 'judge_calls': 0}
    if not judge:
        return result
    # Do not silently score a replayed fixture as live semantic performance.
    if old.get('mode') != 'live':
        return {**result, 'status': 'fixture_not_judged'}
    try:
        with isolated_scope('live') as isolation:
            from .evaluator import _make_state
            from agent.node_agents.final_advice_agent.agent import resolve_for_advice
            state = _make_state(case['input'], case['question'])
            resolved, comparison = resolve_for_advice(state, general=case['input'].get('general', False))
            source, _, _ = source_projection(state, resolved, comparison)
            criteria = add_quality_criteria(deepcopy(case['expected'].get('semantic_checks', [])), has_answer=True)
            for c in criteria:
                if c['group'] == 'ranking':
                    c['group'] = 'candidate'
            with api_phase('judge', enabled=True):
                rows, obs = semantic_checks(judge_case(case, source), prose_observation(final),
                                            judge_criteria(criteria), enabled=True, model=judge_model, guidance=JUDGE_GUIDANCE)
            result['judge_calls'] = obs.get('judge_calls', 0)
            quality, safety = split_judge_rows(rows)
            quality, metrics, info = quality_report(quality, criteria, replay=False, has_answer=True,
                model_calls=(actual.get('diagnostics') or {}).get('model_calls', 0), judge_enabled=True, structural_checks=[])
            safety = safety_result(safety, replay=False, has_answer=True)
            completeness = case_semantic_delivery(quality, case['expected'].get('semantic_checks', []), replay=False, has_answer=True)
            if isolation.get('blocked'):
                return {**result, 'status': 'isolation_violation', 'judge_calls': obs.get('judge_calls', 0)}
            result.update(status='rescored' if info['status'] == 'scored' and safety['status'] in {'pass', 'fail'}
                          and completeness['status'] in {'pass', 'fail', 'not_applicable'}
                          and all(r['status'] in {'pass', 'fail'} for r in quality) else 'review_required',
                          judge=obs, judge_calls=obs.get('judge_calls', 0), checks=[*quality, completeness, safety],
                          judge_source_sha256=digest(source),
                          quality_metrics=metrics, semantic_safety_status=safety['status'],
                          source_basis='current_v9_normalization_of_identical_historical_input')
    except Exception as exc:
        result.update(status='review_required', error_type=type(exc).__name__)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--member')
    parser.add_argument('--judge', action='store_true', help='One new Judge call per stored live answer; no Advice calls')
    parser.add_argument('--judge-model')
    parser.add_argument('--case', nargs='+')
    args = parser.parse_args(argv)
    if args.judge:
        from dotenv import load_dotenv
        load_dotenv(BACKEND / '.env', override=False)
    original = read_results(args.source, member=args.member)
    byid = {c['case_id']: c for c in load_cases('final_advice_agent')}
    if args.case:
        unknown = set(args.case) - {r['case_id'] for r in original}
        if unknown:
            parser.error(f'Unknown historical case IDs: {sorted(unknown)}')
    rows = [rescore_row(r, byid.get(r['case_id']), judge=args.judge, judge_model=args.judge_model)
            for r in original if not args.case or r['case_id'] in args.case]
    payload = {'evaluation_contract': VERSION, 'official': False, 'agent_invocations': 0,
               'historical_results_sha256': digest(original), 'current_gold_sha256': digest(list(byid.values())),
               'judge_enabled': args.judge,
               'judge_calls': sum(r.get('judge_calls', 0) for r in rows), 'rows': rows,
               'note': 'New prose/safety observations only. Historical structural checks, guard verdicts and scores are not replaced.'}
    outdir = ROOT / 'reports' / ('final_advice_rescore_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid4().hex[:6])
    outdir.mkdir(parents=True, exist_ok=False)
    out = outdir / 'rescore.json'
    out.write_text(json.dumps(safe_json(payload), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('Rescore:', out, '| Advice calls: 0 | Judge calls:', payload['judge_calls'])
    if not rows:
        return 1
    if args.judge and any(row['status'] in {'review_required', 'isolation_violation', 'skipped_input_mismatch'} for row in rows):
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
