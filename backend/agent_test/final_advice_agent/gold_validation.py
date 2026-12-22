"""Validation of independent Final Advice cases, before running any API call."""
from __future__ import annotations

import json

STATUSES = {'draft_ready', 'partial', 'blocked', 'needs_input', 'failed'}
ANSWER_STATES = {'draft_ready', 'partial'}
METRIC_IDENTITY = ('name', 'candidate_id', 'scenario_id', 'source_task_id', 'source_run_id', 'goal_ref', 'source_path')
COHORTS = {'baseline_live_61', 'existing_fixture', 'boundary_controls', 'composition_fixture', 'composition_live'}


def validate_v9_cases(cases):
    for case in cases:
        cid = case['case_id']
        inp, exp = case['input'], case['expected']

        def need(ok, message):
            if not ok:
                raise ValueError(f'{cid}: {message}')

        need(('fixture' in inp) != ('state' in inp), 'exactly one fixture or state required')
        need('replay_draft' not in inp or 'live' not in case['modes'], 'replay draft is fixture-only')
        statuses = exp.get('statuses')
        need(isinstance(statuses, list) and bool(statuses) and all(isinstance(s, str) and s in STATUSES for s in statuses)
             and len(set(statuses)) == len(statuses), 'invalid statuses')
        need(set(statuses) <= ANSWER_STATES or not (set(statuses) & ANSWER_STATES), 'ambiguous answer expectation')
        need(type(exp.get('max_model_calls')) is int and 0 <= exp['max_model_calls'] <= 1, 'invalid model budget')
        for field in ('accepted_task_ids', 'blocked_task_ids', 'forbidden_candidate_ids', 'required_omission_codes',
                      'required_prose', 'forbidden_prose', 'required_recovery_reasons'):
            values = exp.get(field, [])
            need(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)
                 and len(values) == len(set(values)), f'invalid or duplicate {field}')
        need(not set(exp.get('accepted_task_ids', [])) & set(exp.get('blocked_task_ids', [])), 'accepted/blocked overlap')
        groups = exp.get('candidate_groups', [])
        need(isinstance(groups, list) and all(isinstance(g, dict) and isinstance(g.get('task_id'), str)
             and isinstance(g.get('candidate_ids'), list) and all(isinstance(v, str) and v for v in g['candidate_ids'])
             and len(set(g['candidate_ids'])) == len(g['candidate_ids']) for g in groups), 'invalid candidate groups')
        need(len({g['task_id'] for g in groups}) == len(groups), 'duplicate candidate groups')
        for group in groups:
            need(not set(group['candidate_ids']) & set(exp.get('forbidden_candidate_ids', [])), 'required/forbidden candidate overlap')
        metrics = exp.get('metric_values', [])
        need(isinstance(metrics, list) and all(isinstance(m, dict) and isinstance(m.get('name'), str)
             and isinstance(m.get('source_task_id'), str) and 'value' in m and 'unit' in m for m in metrics), 'invalid metric rule')
        identities = [json.dumps({k: m[k] for k in METRIC_IDENTITY if k in m}, sort_keys=True, ensure_ascii=False) for m in metrics]
        need(len(identities) == len(set(identities)), 'duplicate metric identity')
        for rule in exp.get('forbidden_metrics', []):
            need(isinstance(rule, dict) and bool(rule), 'invalid forbidden metric rule')
            need(not any(all(k in m and type(m[k]) is type(v) and m[k] == v for k, v in rule.items()) for m in metrics),
                 'required/forbidden metric overlap')
        criteria = exp.get('semantic_checks', [])
        need(isinstance(criteria, list) and all(isinstance(c, dict) and isinstance(c.get('id'), str)
             and c['id'].startswith('case_semantic_') and c.get('group') in {'individual', 'candidate', 'grounding', 'synthesis', 'quality', 'ranking'}
             and isinstance(c.get('description'), str) and c['description'].strip() for c in criteria), 'invalid semantic criteria')
        need(len({c['id'] for c in criteria}) == len(criteria), 'duplicate semantic criterion')
        if 'evaluation_cohort' in exp:
            need(exp['evaluation_cohort'] in COHORTS, 'unknown evaluation cohort')
        for rule in exp.get('prose_occurrences', []):
            need(isinstance(rule, dict) and rule.get('field') in {'summary', 'body'} and isinstance(rule.get('text'), str)
                 and bool(rule['text']) and type(rule.get('count')) is int and rule['count'] >= 0, 'invalid prose occurrence rule')
        if 'reflection_advisory' in inp:
            advisory = inp['reflection_advisory']
            need(isinstance(advisory, dict) and advisory.get('schema_version') == 'reflection.v1'
                 and isinstance(advisory.get('findings'), list) and bool(advisory['findings']), 'invalid fixed advisory')
        if 'history' in inp:
            need(isinstance(inp['history'], list) and all(isinstance(m, dict) and m.get('role') in {'user', 'assistant'}
                 and isinstance(m.get('content'), str) for m in inp['history']), 'invalid history')
    return cases
