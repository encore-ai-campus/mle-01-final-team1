"""Offline strict Supervisor rescoring. Preserve real observations; never rerun agents."""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from .schema import ROOT, read, write, load_cases, load_metrics, digest
from .report import classify, report, record
from ..supervisor.strict_observation import grade_template_calls
from ..supervisor.evaluation_diagnostics import evaluate_boundary
from ..supervisor.observations import decision_status


def rescore(source, out=None):
    source = Path(source).resolve(strict=True)
    old_rows = read(source)
    if not isinstance(old_rows, list) or not old_rows:
        raise ValueError('Expected nonempty Supervisor results.json array')
    cases = {c['case_id']: c for c in load_cases('supervisor')}
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ') + '_' + uuid4().hex[:6]
    target = Path(out).resolve() if out else ROOT / 'reports' / ('supervisor_rescore_' + run_id) / 'supervisor'
    seen = set()
    rows = []
    config = load_metrics('supervisor')
    for old in old_rows:
        cid = old.get('case_id')
        case = cases.get(cid)
        if not case or cid in seen or old.get('agent', 'supervisor') != 'supervisor':
            raise ValueError('Unknown, duplicate, or non-Supervisor case: ' + str(cid))
        seen.add(cid)
        if any(old.get(key) != case[key] for key in ('question', 'input', 'expected')):
            raise ValueError('Source question/input/answer mismatch: ' + cid + '; run the current gold again')
        actual = deepcopy(old.get('actual'))
        if isinstance(actual, dict) and actual.get('runtime_version') in {'strict_v7_4_split_extraction', 'strict_v7_5_structured_input', 'strict_v7_6_stability'}:
            raise ValueError('Split/structured results require their original versioned evaluator; legacy v7.2 rescore is not comparable')
        obs = deepcopy(old.get('observations') or {})
        obs.update(source='historical_record', original_mode=old.get('mode'), judge_calls=0)
        checks, metrics, issue = [], {}, None
        runtime_error = old.get('status') == 'execution_error' or old.get('runtime_execution_error') is True
        # Historical legacy plans or empty traces cannot establish v7 template binding.
        if isinstance(actual, dict) and str(actual.get('runtime_version', '')).startswith('strict_v7') and old.get('status') not in {'not_run', 'not_supported'}:
            if runtime_error and not actual.get('runtime_error_details'):
                actual['runtime_error_details'] = {k: old[k] for k in ('contract_code', 'error_type') if k in old}
            checks, metrics = grade_template_calls(case['expected'], actual, obs)
            issue = evaluate_boundary(case['expected'], actual, checks, metrics, runtime_error=runtime_error)
            obs['decision_status'] = decision_status(actual)
        row = record(case, actual, checks, metrics=metrics, observations=obs,
                     review='Offline diagnostic only; no new execution or Judge calls')
        row.update(agent='supervisor', mode='rescore', run_id=run_id, eligible_for_aggregation=False, source_status=old.get('status'))
        if issue:
            row['evaluation_issue'] = issue
        if runtime_error:
            row.update(runtime_execution_error=True, **{k:old[k] for k in ('error_type','contract_code','error_stage') if k in old})
            if issue == 'expected_rejection':
                row['expected_runtime_rejection'] = True
            elif issue != 'fixture_blocked':
                row['status'] = 'execution_error'
        if old.get('status') in {'not_run','not_supported'}:
            row['status'] = old['status']
        rows.append(classify(row, config))
    root = (ROOT / 'reports').resolve()
    if not target.is_relative_to(root):
        raise ValueError('Rescore output must be a new directory under agent_test/reports')
    target.mkdir(parents=True, exist_ok=False)
    meta = {'agent':'supervisor','mode':'rescore','run_id':run_id,'planned_cases':len(rows),'planned_official':0,
            'gold_hash':digest([cases[c] for c in sorted(seen)]),'metrics_hash':digest(config),'evaluation_contract':'agent_eval.v7_2_template_calls_rescore',
            'source_file':str(source),'source_hash':digest(old_rows),'status':'finished'}
    summary = report(target, rows, meta, config)
    write(target / 'rescore_source.json', {'source_file':str(source),'source_hash':meta['source_hash'],'original_rows':len(rows),'note':'No agent/model/DB calls; matching gold only. Historical observation gaps remain review.'})
    return {'output':str(target),'summary':summary}
