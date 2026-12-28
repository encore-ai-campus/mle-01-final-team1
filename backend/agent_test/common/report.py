from __future__ import annotations
import csv
from collections import Counter, defaultdict
from statistics import mean
from .schema import write, safe_json
from .metrics import aggregate, percentile
from .diagnostics import diagnostic_status


def record(case, actual, checks, *, metrics=None, observations=None, review=None):
    return {'case_id':case['case_id'], 'question':case['question'], 'kind':case['kind'],
            'gold_status':case['gold_status'], 'input':case['input'], 'expected':case['expected'],
            'actual':actual, 'checks':checks, 'case_metrics':metrics or {}, 'observations':observations or {},
            'review_note':review}


def classify(row, config):
    if row.get('status') in {'execution_error','not_run','not_supported'}:
        row['diagnostic_status']=row['status']
        if row.get('observations', {}).get('grading_scope') == 'template_identity_and_model_calls_only':
            row['failed_checks'] = [c for c in row['checks'] if c.get('status') == 'fail']
            row['critical_error'] = any(c.get('critical') for c in row['failed_checks'])
        return row
    score, groups = aggregate(row['checks'], config['weights'])
    row['score'], row['group_scores']=score,groups
    from ..final_advice_agent.grading_completion import (
        SUPPORTED_CONTRACTS, apply_completion,
    )
    if config.get('evaluation_contract') in SUPPORTED_CONTRACTS:
        apply_completion(row, config)
        score = row['score']
    row['critical_error']=any(c['critical'] and c['status']=='fail' for c in row['checks'])
    failed=[c for c in row['checks'] if c['status']=='fail']
    pending=any(c['status']=='review' for c in row['checks']) or bool(row.get('review_note'))
    row['failed_checks']=failed
    row['diagnostic_status']=diagnostic_status(row,config)
    applicable=[c for c in row['checks'] if c.get('status')!='not_applicable']
    row['check_coverage']=sum(c.get('score') is not None for c in applicable)/len(applicable) if applicable else None
    row['status']=('review_required' if row.get('eligible_for_aggregation') is False or row['gold_status'] not in {'approved','frozen'}
                   else 'failed' if row['critical_error'] or (score is not None and score < config['pass_threshold'])
                   or any(c['name'] in config.get('must_pass',[]) for c in failed)
                   else 'review_required' if pending or score is None or row['gold_status'] not in {'approved','frozen'}
                   else 'passed')
    if row.get('evaluation_issue') == 'fixture_blocked':
        # Partial independent groups remain visible; no overall case score.
        row['score'] = None
    return row


def report(out, rows, metadata, config):
    rows=safe_json(rows)
    # Retain failure annotations in the authoritative result, not duplicate files.
    for row in rows:
        if row['status']=='failed':
            row.setdefault('failure_type','evaluation_check_failed')
            row.setdefault('root_cause',None)
            row.setdefault('root_cause_status','unverified')
    counts=Counter(r['status'] for r in rows)
    total=metadata['planned_cases']
    measured=[r for r in rows if r['status'] in {'passed','failed','review_required'}]
    completed=[r for r in measured if not r.get('runtime_execution_error')]
    observed_rows = ([r for r in rows if r['status'] in {'passed', 'failed', 'review_required', 'execution_error'}]
                     if metadata['agent'] in {'supervisor', 'final_advice_agent'} else measured)
    official_all=[r for r in measured if r['gold_status'] in {'approved','frozen'} and r.get('eligible_for_aggregation',True) and r['status'] in {'passed','failed'}]
    judged_subset=[r for r in official_all if r.get('evaluation_scope')=='judged_subset'] if metadata['agent']=='policy_agent' else []
    official=[r for r in official_all if r.get('evaluation_scope')!='judged_subset']
    reviewed=[r for r in official if r['status'] in {'passed','failed'}]
    collected=defaultdict(list)
    for r in official:
        for k,v in r.get('case_metrics',{}).items():
            if type(v) in (int,float): collected[k].append(v)
    observed=defaultdict(list)
    for r in observed_rows:
        for k,v in r.get('case_metrics',{}).items():
            if type(v) in (int,float): observed[k].append(v)
    vals=[r['elapsed_seconds'] for r in rows if r.get('elapsed_seconds') is not None and r['status']!='not_run']
    if metadata.get('agent') == 'e2e' and metadata.get('repeat', 1) > 1:
        vals = [attempt['elapsed_seconds'] for row in rows
                for attempt in (row.get('stability') or {}).get('attempts', [row])
                if attempt.get('elapsed_seconds') is not None and attempt.get('status') != 'not_run']
    group_scores=defaultdict(list)
    for r in official:
        for k,v in r.get('group_scores',{}).items():
            if v is not None:group_scores[k].append(v)
    planned_official=metadata.get('planned_official',0)-metadata.get('planned_judged_subset',0)
    summary={'agent':metadata['agent'],'mode':metadata['mode'],'planned_cases':total,'recorded_cases':len(rows),
             'status_counts':dict(counts),'planned_approved_or_frozen':planned_official,'graded_cases':len(reviewed),
             'pass_rate_planned':sum(r['status']=='passed' for r in reviewed)/planned_official if planned_official and reviewed else None,
             'grading_coverage':len(reviewed)/planned_official if planned_official else None,
             'execution_coverage':len(completed)/total if total else None,
             'mean_score_measured_only':mean([r['score'] for r in official if r.get('score') is not None]) if any(r.get('score') is not None for r in official) else None,
             'metrics':{k:{'mean':mean(v),'n':len(v)} for k,v in collected.items()},
             'observed_metrics':{k:{'mean':mean(v),'n':len(v)} for k,v in observed.items()},
             'observed_metrics_note':'Diagnostic only, including draft/review cases; not official KPI.',
             'group_scores':{k:{'mean':mean(v),'n':len(v)} for k,v in group_scores.items()},
             'latency_seconds':{'mean':mean(vals) if vals else None,'p95':percentile(vals,.95),'n':len(vals)},
             'llm_calls':None,'total_tokens':None,'judge_calls':None,'judge_total_tokens':None,
             'critical_errors':sum(bool(r.get('critical_error')) for r in rows),
             'pass_threshold':config['pass_threshold'],'weights':config['weights'],
             'note':'Approved/frozen cases only for KPI aggregation. Fixture, live and API E2E runs are distinct; draft results are not official scores.'}
    if metadata['agent'] == 'e2e':
        from ..e2e.stability import capability_rows
        summary['capabilities'] = capability_rows(rows)
    if metadata['agent'] == 'supervisor':
        from ..supervisor.evaluation_diagnostics import observation_coverage
        summary['observed_metrics_note'] = ('Independent measured values, including runtime errors. '
            'Fixture-blocked template scores are unmeasured; each metric has its own denominator. Not official KPI.')
        summary['evaluation_issue_counts'] = dict(Counter(r['evaluation_issue'] for r in rows if r.get('evaluation_issue')))
        summary['supervisor_observation_coverage'] = observation_coverage(rows)
    if metadata['agent'] == 'final_advice_agent':
        from ..final_advice_agent.evaluation_contract import answer_coverage
        from ..final_advice_agent.composition_evaluation import evaluation_summary
        summary['final_advice_answer_coverage'] = answer_coverage(rows, mode=metadata['mode'], contract_version=config.get('evaluation_contract'))
        summary.update(evaluation_summary(rows))
        summary['source_changed_during_run'] = metadata.get('source_changed_during_run')
        summary['observed_metrics_note'] = ('Diagnostic only; quality means use fully scored answers only. '
            'See final_advice_answer_coverage for intended-answer and generation denominators.')
    if metadata['agent']=='policy_agent':
        subset_metrics=defaultdict(list)
        for row in judged_subset:
            for key,value in row.get('case_metrics',{}).items():
                if type(value) in (int,float):subset_metrics[key].append(value)
        subset_planned=metadata.get('planned_judged_subset',0)
        summary['judged_subset']={
            'planned_cases':subset_planned,'graded_cases':len(judged_subset),
            'passed':sum(row['status']=='passed' for row in judged_subset),
            'failed':sum(row['status']=='failed' for row in judged_subset),
            'grading_coverage':len(judged_subset)/subset_planned if subset_planned else None,
            'mean_score_measured_only':mean([row['score'] for row in judged_subset if row.get('score') is not None]) if any(row.get('score') is not None for row in judged_subset) else None,
            'metrics':{key:{'mean':mean(values),'n':len(values)} for key,values in subset_metrics.items()},
            'note':'Only human-judged policy IDs are scored. Unjudged candidates are neutral; this is not full-catalog Precision or Recall.'}
    for key in ('llm_calls','total_tokens','judge_calls','judge_total_tokens'):
        known=[r['observations'][key] for r in rows if type(r.get('observations',{}).get(key)) is int]
        summary[key]={'sum':sum(known),'n':len(known)} if known else None
    roles=('decision_calls','planner_calls','profile_calls','memory_calls','advice_snapshot_calls','advice_calls','decision_tokens','planner_tokens','advice_tokens','replay_calls','context_prepare_calls','legacy_profile_calls','legacy_memory_calls','integrated_memory_requests','classification_calls','fallback_calls','profile_reads','snapshot_reads','profile_writes','memory_writes','embedding_calls')
    if metadata['agent'] == 'supervisor':
        roles += ('decision_api_attempts', 'decision_invocations', 'primary_decision_calls', 'additional_decision_calls', 'decision_budget_events',
                  'information_extraction_calls', 'combined_extraction_additions_calls', 'semantic_selection_calls')
    summary['role_observations']={}
    for key in roles:
        known=[r['observations'][key] for r in rows if type(r.get('observations',{}).get(key)) is int]
        if known: summary['role_observations'][key]={'sum':sum(known),'n':len(known),'unknown':len(rows)-len(known)}
    summary['diagnostic_status_counts']=dict(Counter(r.get('diagnostic_status',r['status']) for r in rows))
    summary['decision_status_counts']=dict(Counter(r['observations']['decision_status'] for r in rows if r.get('observations',{}).get('decision_status')))
    summary['decision_diagnostics']={}
    decision_keys = ('decision_observed_exact_match', 'decision_attempt_exact_match', 'decision_contract_error')
    if metadata['agent'] == 'supervisor':
        decision_keys += ('primary_template_id_exact_match', 'template_load_observed',
                          'template_absence_exact_match', 'expected_rejection_exact_match',
                          'primary_decision_exact_match', 'additional_decision_exact_match',
                          'second_stage_necessity_accuracy', 'strict_no_planner', 'applied_template_exact_match',
                          'loaded_selection_exact_match', 'scenario_selection_accuracy', 'decision_api_attempts_exact_match',
                          'primary_decision_calls_exact_match', 'additional_decision_calls_exact_match', 'planner_calls_exact_match',
                          'extraction_contract_match')
    for key in decision_keys:
        known=[r.get('case_metrics',{}).get(key) for r in rows if type(r.get('case_metrics',{}).get(key)) in (int,float)]
        summary['decision_diagnostics'][key]={'mean':mean(known) if known else None,'correct_or_count':sum(known),'n':len(known)}
    summary['timings_seconds']={}
    for key in ('agent_execution_seconds','judge_seconds','evaluation_without_judge_seconds','native_evaluator_seconds'):
        known=[r[key] for r in rows if type(r.get(key)) in (int,float)]
        summary['timings_seconds'][key]={'mean':mean(known) if known else None,'p95':percentile(known,.95),'n':len(known)}
    if 'trace' in metadata:summary['trace']=metadata['trace']
    write(out/'metadata.json',metadata)
    write(out/'results.json',rows)
    write(out/'metrics.json',summary)
    # Status subsets are views of results.json; summary.md lists their case IDs.
    with (out/'summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
        cols=['case_id','kind','gold_status','status','diagnostic_status','score','check_coverage','elapsed_seconds','agent_execution_seconds','judge_seconds','critical_error','failed_checks']
        if metadata['agent'] == 'supervisor':
            cols += ['evaluation_issue', 'runtime_execution_error', 'expected_runtime_rejection', 'error_type', 'contract_code']
        w=csv.DictWriter(f,fieldnames=cols);w.writeheader()
        for r in rows:w.writerow({**{k:r.get(k) for k in cols if k!='failed_checks'},'failed_checks':';'.join(c['name'] for c in r.get('failed_checks',[]))})
    return summary
