"""Build synthetic accepted-result / prepared-context snapshots, not live search data.

The adapter represents the existing deterministic preparation boundary. The
production Reflection stage, gate, projector, validator, budget and retry logic
run unmodified. All reference IDs are assigned once in deterministic input order.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from types import SimpleNamespace


def build_snapshot(case):
    inp = deepcopy(case['input'])
    tasks, coverage, results, reviews, refs, items = [], [], {}, {}, [], {}
    counts = Counter()
    for source in inp['tasks']:
        tid = source['task_id']
        sid = source.get('scenario_id')
        run = f'run_{tid}'
        status = source.get('coverage', 'covered')
        task = {'task_id': tid, 'run_id': run, 'status': 'completed',
                'agent': source['agent'], 'objective': source['objective'],
                'scenario_id': sid, 'depends_on': source.get('depends_on', [])}
        if 'search_spec' in source:
            task['search_spec'] = source['search_spec']
        if 'logical_id' in source:
            task['candidate_scope'] = {'template_task_id': source['logical_id']}
        tasks.append(task)
        identity = {'source_task_id': tid, 'source_run_id': run,
                    'scenario_id': sid, 'plan_revision': 1}
        evidence = []
        data = {'metrics': []} if task['agent'] == 'fund' else {
            'mode': (task.get('search_spec') or {}).get('mode', 'recommendations'),
            'search_meta': {'outcome': 'found' if source['references'] else 'no_match'},
            'candidates': [], 'facts': []}
        raw_fact = source.get('raw_fact', {})
        for index, spec in enumerate(source['references'], 1):
            kind = spec['kind']
            ev = f'fixture:{tid}:{index}'
            evidence.append(ev)
            visible = True
            if kind == 'F':
                fact_status = raw_fact.get('status', spec.get('status', 'verified'))
                fact_ref = ev if raw_fact.get('ref', 'valid') == 'valid' else (
                    'fixture:unrelated:99' if raw_fact.get('ref') == 'mismatch' else None)
                value = spec.get('value') if fact_status != 'unknown' else None
                data['facts'].append({'fact_id': f'{tid}_fact_{index}', 'field': spec['field'],
                                      'status': fact_status, 'value': value,
                                      'entity_ref': {'kind': task['agent'], 'id': f'fixture_{tid}'},
                                      'evidence_ref': fact_ref, 'source_kind': 'catalog',
                                      'unit': spec.get('unit'), **{k: deepcopy(spec[k]) for k in ('entity_ref', 'target_name', 'institution_name', 'as_of') if k in spec}})
                visible = fact_status in ('verified', 'user_reported') and fact_ref == ev
                if len(source['references']) == 1:
                    data['mode'] = 'facts'
            elif kind == 'M':
                data['metrics'].append({**spec, 'evidence_ref': ev})
            elif kind == 'C':
                candidate = {'candidate_id': f'{tid}_candidate_{index}', 'name': spec['name'],
                             'availability': spec.get('availability', 'active'),
                             'eligibility': deepcopy(spec.get('eligibility', {'status': 'needs_check'})),
                             'key_attributes': {}, 'evidence_refs': [ev]}
                candidate['product_type' if task['agent'] == 'product' else 'policy_category'] = spec['category']
                data['candidates'].append(candidate)
            if not visible:
                continue
            counts[kind] += 1
            key = f'{kind}{counts[kind]:04d}'
            ref = {**spec, 'ref': key, 'source_task_id': tid, 'source_run_id': run, 'scenario_id': sid}
            if kind == 'S' and 'descriptor_kind' in spec:
                ref['kind'] = spec['descriptor_kind']
            payload = dict(identity)
            internal = {}
            if kind == 'C':
                payload = {'source_task_id': tid, 'source_run_id': run,
                           'candidate_id': f'{tid}_candidate_{index}'}
                internal = {'source': dict(identity)}
            items[key] = {'kind': kind, 'payload': payload, 'internal': internal}
            refs.append(ref)
        if task['agent'] != 'fund' and data['facts'] and data['candidates']:
            data['mode'] = 'mixed'
        if task['agent'] == 'fund' and type(source.get('fixture_horizon_months')) is int:
            horizon = source['fixture_horizon_months']
            ev = f'calc:{tid}:{run}:projection'
            evidence.append(ev)
            data['calculations'] = [{'tool': 'project_future_assets', 'status': 'completed',
                                     'evidence_ref': ev, 'data': {'horizon_months': horizon}}]
            data['calculation_evidence'] = {ev: {'tool': 'project_future_assets', 'inputs': {'horizon_months': horizon}}}
        results[tid] = {'task_id': tid, 'run_id': run, 'plan_revision': 1,
                        'scenario_id': sid, 'status': 'completed', 'summary': '합성 평가 결과',
                        'data': data, 'evidence_refs': evidence, 'warnings': [], 'needed_fields': []}
        reviews[tid] = {'target_run_id': run, 'acceptance': {'status': 'passed', 'issues': []}}
        coverage.append({'task_id': tid, 'scenario_id': sid, 'status': status,
                         'reason_codes': source.get('reason_codes', []),
                         'reference_count': sum(r['source_task_id'] == tid for r in refs)})
    question = case['question']
    scenarios = inp.get('scenarios', [])
    intent = {'purpose': inp.get('purpose', question), 'operation': 'compare' if scenarios else 'new'}
    plan = {'revision': 1, 'tasks': tasks, 'review_retry_count': int(bool(inp.get('prior_retry')))}
    state = {'messages': [{'role': 'user', 'content': question}],
             'consultation_id': f"eval_{case['case_id']}", 'turn_id': f"turn_{case['case_id']}",
             'phase': 'executing', 'intent': intent, 'execution_plan': plan,
             'scenario_state': {'scenarios': scenarios} if scenarios else None,
             'agent_results': results, 'review_results': reviews, 'pending_input': [],
             'workflow_report': {'status': 'running', 'stages': [], 'tasks': {}, 'waves': [], 'replans': []}}
    branches = [{'scenario_id': sid, 'evaluations': [g for g in inp.get('groups', []) if g.get('scenario_id') == sid]}
                for sid in dict.fromkeys(g.get('scenario_id') for g in inp.get('groups', []))]
    context = {'mode': 'analysis', 'question': question, 'intent': intent,
               'references': refs, 'scenarios': scenarios,
               'comparison': {'status': inp.get('comparison_status', 'not_requested')},
               'objective_coverage': {'status': 'partial' if any(t['status'] != 'covered' for t in coverage) else 'covered',
                                      'tasks': coverage, 'goals': inp.get('goals', [])},
               'input_conditions': inp.get('input_conditions', [])}
    resolved = SimpleNamespace(accepted=results, items=items, general=False, info_template=None,
                               omissions=inp.get('omissions', []), advice_hierarchy={'branches': branches})
    return state, resolved, context


def native_snapshot(case):
    """Synthetic accepted search result, real resolver/preparer in the runner.

    Native supplementary cases use only facts/candidates with genuine native
    envelope shapes. Their content is synthetic, not a real catalog disclosure.
    """
    state, _, _ = build_snapshot(case)
    for task in state['execution_plan']['tasks']:
        if task['agent'] not in ('product', 'policy'):
            raise ValueError('Native lane currently supports search snapshots only')
        result = state['agent_results'][task['task_id']]
        for fact in result['data']['facts']:
            if fact['field'] != 'rate_options' or not isinstance(fact.get('value'), list):
                continue
            for option in fact['value']:
                for name in ('base_rate', 'max_rate', 'min_rate', 'average_rate', 'term_months'):
                    ref = (option.get(name) or {}).get('evidence_ref')
                    if isinstance(ref, str) and ref not in result['evidence_refs']:
                        result['evidence_refs'].append(ref)
    state['intent']['profile_update_status'] = 'not_needed'
    return state
