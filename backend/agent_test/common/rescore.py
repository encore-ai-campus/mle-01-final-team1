"""Offline Supervisor v3 rescoring. New directory, never modifies source report/gold."""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from .schema import ROOT, read, write, load_cases, load_metrics, digest
from .report import classify, report, record
from ..supervisor.scenario_gold_checks import grade
from ..supervisor.observations import decision_status


def rescore(source, out=None):
    source = Path(source).resolve(strict=True)
    old_rows = read(source)
    if not isinstance(old_rows, list) or not old_rows:
        raise ValueError('Expected nonempty Supervisor results.json array')
    cases = {c['case_id']: c for c in load_cases('supervisor')}
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ') + '_' + uuid4().hex[:6]
    target = Path(out).resolve() if out else ROOT / 'reports' / ('supervisor_rescore_' + run_id) / 'supervisor'
    # Validate every source row and exact gold identity before creating output.
    seen = set()
    from agent.supervisor.planning.scenarios.registry import strategy_ids
    rows = []
    config = load_metrics('supervisor')
    for old in old_rows:
        cid = old.get('case_id')
        case = cases.get(cid)
        if not case or cid in seen or old.get('agent', 'supervisor') != 'supervisor':
            raise ValueError('Unknown, duplicate, or non-Supervisor case: ' + str(cid))
        seen.add(cid)
        if any(old.get(key) != case[key] for key in ('question', 'input', 'expected')):
            raise ValueError('Source question/input/answer mismatch: ' + cid)
        actual = deepcopy(old.get('actual'))
        checks, metrics = grade(case['expected'], actual, strategy_ids=strategy_ids())
        # A prior free-form judge cannot establish pointer evidence. Never recycle scores.
        from .metrics import check
        for c in case['expected'].get('semantic_checks', []):
            checks.append(check(c['id'], c.get('group', 'plan'), expected=c['description'], critical=c.get('critical', False), note='Historical judge not revalidated; offline structural rescore only'))
        # Reuse only clearly independent structural checks recorded before judge.
        from ..supervisor.scenario_gold_checks import legacy_independent_checks
        checks = legacy_independent_checks(old.get('checks', [])) + checks
        row = record(case, actual, checks, metrics=metrics, observations={'source': 'historical_record', 'original_mode': old.get('mode'), 'judge_calls': 0, 'decision_status': decision_status(actual)}, review='Offline partial evidence; no new Agent or Judge calls')
        row.update(agent='supervisor', mode='rescore', run_id=run_id, eligible_for_aggregation=False, source_status=old.get('status'))
        if old.get('status') in {'execution_error', 'not_run', 'not_supported'}:
            row['status'] = old['status']
            row['error_type'] = old.get('error_type')
        rows.append(classify(row, config))
    # Never overwrite prior reports, golden directories, or repository files.
    root = (ROOT / 'reports').resolve()
    if not target.is_relative_to(root):
        raise ValueError('Rescore output must be a new directory under agent_test/reports')
    target.mkdir(parents=True, exist_ok=False)
    meta = {'agent': 'supervisor', 'mode': 'rescore', 'run_id': run_id, 'planned_cases': len(rows), 'planned_official': 0,
            'gold_hash': digest([cases[c] for c in sorted(seen)]), 'metrics_hash': digest(config), 'evaluation_contract': 'agent_eval.v3-rescore', 'source_file': str(source), 'source_hash': digest(old_rows), 'status': 'finished'}
    summary = report(target, rows, meta, config)
    write(target / 'rescore_source.json', {'source_file': str(source), 'source_hash': meta['source_hash'], 'original_rows': len(rows), 'note': 'No agent/model/DB calls; historical observation gaps remain review.'})
    return {'output': str(target), 'summary': summary}
