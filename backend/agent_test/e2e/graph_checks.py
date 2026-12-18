"""Deterministic graph E2E oracle. No LLM judge, no expected data in runtime."""
from __future__ import annotations

from collections import Counter

from ..common.metrics import check, na

VERSION = 'agent_eval.graph_e2e.v1'
IDENTITY = ('task_id', 'run_id', 'plan_revision', 'scenario_id')
AGENTS = {'product', 'policy', 'fund'}
SUCCESS = {'completed', 'partial'}


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def identity(value):
    return tuple(obj(value).get(k) for k in IDENTITY)


def pending(state):
    return [q for q in rows(state.get('pending_input')) if q.get('status') == 'pending']


def validate_case(case):
    """Reject misspelled/empty oracle rules instead of silently passing a case."""
    inp, exp = case['input'], case['expected']
    if set(inp) - {'profile', 'turns', 'fault'} or set(exp) != {'turns'}:
        raise ValueError('GRAPH_E2E_UNKNOWN_CASE_KEYS')
    steps, rules = inp.get('turns'), exp.get('turns')
    if not isinstance(steps, list) or not steps or not isinstance(rules, list) or len(steps) != len(rules):
        raise ValueError('GRAPH_E2E_TURN_COUNT')
    if steps[0].get('message') != case['question'] or 'answers' in steps[0]:
        raise ValueError('GRAPH_E2E_FIRST_TURN')
    if 'profile' in inp and (not isinstance(inp['profile'], dict) or set(inp['profile']) - {'basic_profile', 'financial_profile'}):
        raise ValueError('GRAPH_E2E_PROFILE')
    if 'fault' in inp and (not isinstance(inp['fault'], dict) or set(inp['fault']) != {'agent'} or inp['fault']['agent'] not in AGENTS):
        raise ValueError('GRAPH_E2E_FAULT')
    keys = {'statuses', 'required_agents', 'allowed_agents', 'accepted_agents', 'forbidden_accepted_agents',
            'dependencies', 'branch_ids', 'metrics', 'question_fields', 'no_question_fields', 'profile_calls',
            'facts_agents', 'candidate_agents', 'fault_required', 'same_consultation', 'no_reclassification', 'min_distinct_tasks'}
    for step, rule in zip(steps, rules):
        if not isinstance(step, dict) or set(step) - {'message', 'answers'} or not isinstance(step.get('message'), str) or not step['message'].strip():
            raise ValueError('GRAPH_E2E_STEP')
        if 'answers' in step and (not isinstance(step['answers'], dict) or not step['answers']):
            raise ValueError('GRAPH_E2E_SCRIPTED_ANSWERS')
        if not isinstance(rule, dict) or set(rule) - keys or not isinstance(rule.get('statuses'), list) or not rule['statuses'] or not set(rule['statuses']) <= SUCCESS | {'waiting_for_user', 'failed'}:
            raise ValueError('GRAPH_E2E_RULE')
        for k in ('required_agents', 'allowed_agents', 'accepted_agents', 'forbidden_accepted_agents', 'facts_agents', 'candidate_agents'):
            if k in rule and (not isinstance(rule[k], list) or not set(rule[k]) <= AGENTS):
                raise ValueError('GRAPH_E2E_AGENT_RULE')
        if not set(rule.get('required_agents', [])) <= set(rule.get('allowed_agents', AGENTS)):
            raise ValueError('GRAPH_E2E_AGENT_CONFLICT')
        if any(not isinstance(d, list) or len(d) != 2 or not set(d) <= AGENTS for d in rule.get('dependencies', [])):
            raise ValueError('GRAPH_E2E_DEPENDENCY_RULE')
        for m in rule.get('metrics', []):
            if not isinstance(m, dict) or set(m) != {'name', 'value', 'unit', 'scenario_id'} or type(m['value']) not in (int, float):
                raise ValueError('GRAPH_E2E_METRIC_RULE')
        if 'min_distinct_tasks' in rule and (not isinstance(rule['min_distinct_tasks'], dict) or not set(rule['min_distinct_tasks']) <= AGENTS or any(type(n) is not int or n < 1 for n in rule['min_distinct_tasks'].values())):
            raise ValueError('GRAPH_E2E_DISTINCT_TASK_RULE')
        if 'profile_calls' in rule and (not isinstance(rule['profile_calls'], list) or not rule['profile_calls'] or any(type(n) is not int or n < 0 for n in rule['profile_calls'])):
            raise ValueError('GRAPH_E2E_PROFILE_RULE')
        for k in ('branch_ids', 'question_fields', 'no_question_fields'):
            if k in rule and (not isinstance(rule[k], list) or any(not isinstance(v, str) or not v for v in rule[k])):
                raise ValueError('GRAPH_E2E_LIST_RULE')
        for k in ('fault_required', 'same_consultation', 'no_reclassification'):
            if k in rule and type(rule[k]) is not bool:
                raise ValueError('GRAPH_E2E_BOOL_RULE')


def grade_turn(turn, rule, previous=None):
    """Grade observed State, actual binding calls and actual wire records.

    Fault injection is explicitly marked; never infer an agent was invoked from a plan.
    Previous revisions are allowed in the execution trace, never in current results.
    """
    state, checks = turn['state'], []
    report = obj(state.get('workflow_report'))
    plan = obj(state.get('execution_plan'))
    tasks = rows(plan.get('tasks'))
    by_id = {t.get('task_id'): t for t in tasks}
    results, reviews = obj(state.get('agent_results')), obj(state.get('review_results'))
    branches = rows(obj(state.get('scenario_state')).get('scenarios'))
    branch_ids = {s.get('id') for s in branches}
    invocations = turn.get('invocations', [])
    wires = turn.get('profile_wires', [])
    response = obj(report.get('response'))
    status = report.get('status')
    questions = pending(state)
    fields = {f for q in questions for f in q.get('fields', [])}

    def add(name, group, passed, expected=None, actual=None):
        checks.append(check(name, group, bool(passed), expected=expected, actual=actual, critical=True))

    add('terminal_status', 'completion', status in rule['statuses'], rule['statuses'], status)
    add('response_present', 'completion', bool(isinstance(response.get('answer'), str) and response['answer'].strip()))
    stages = [r.get('stage') for r in rows(report.get('stages'))]
    add('execution_observed', 'completion', bool(stages) and stages[0] == 'entry' and 'supervisor' in stages, actual=stages)
    if status in SUCCESS:
        add('verified_delivery', 'completion', state.get('phase') == 'completed'
            and obj(state.get('final_advice')).get('validation') == 'passed'
            and obj(report.get('output_guard')).get('status') == 'passed'
            and 'renderer' in stages and state.get('advice_draft') is None)
    elif status == 'waiting_for_user':
        add('waiting_contract', 'completion', state.get('phase') == 'waiting_for_user' and bool(questions)
            and state.get('final_advice') is None and not report.get('financial_advice_available'))
    elif status == 'failed':
        add('failed_contract', 'completion', state.get('final_advice') is None and not report.get('financial_advice_available'))
    else:
        add('known_terminal_state', 'completion', False, actual=status)

    dag_ok = len(by_id) == len(tasks) and None not in by_id and len(branch_ids) == len(branches) and None not in branch_ids
    for task in tasks:
        deps = task.get('depends_on')
        sid = task.get('scenario_id')
        if (task.get('agent') not in AGENTS or sid not in branch_ids | {None} or not isinstance(deps, list)
                or len(set(deps)) != len(deps) or any(d not in by_id or d == task['task_id'] or by_id[d].get('scenario_id') not in (None, sid) for d in deps)):
            dag_ok = False
    remaining = set(by_id)
    while remaining and dag_ok:
        ready = {tid for tid in remaining if not set(by_id[tid]['depends_on']) & remaining}
        if not ready:
            dag_ok = False
            break
        remaining -= ready
    add('dag_and_branch_isolation', 'integration', dag_ok)

    current_ok = True
    for tid, out in results.items():
        task = by_id.get(tid)
        if (not task or not isinstance(out, dict) or identity(out) != (tid, task.get('run_id'), plan.get('revision'), task.get('scenario_id'))
                or not task.get('run_id') or out.get('status') != task.get('status')):
            current_ok = False
    for task in tasks:
        if task.get('status') in {'completed', 'needs_input'} and task.get('task_id') not in results:
            current_ok = False
    add('current_result_identity', 'integration', current_ok)
    add('no_running_tasks_at_exit', 'integration', all(t.get('status') != 'running' for t in tasks))
    add('outbox_drained', 'integration', not state.get('agent_outbox'))

    actual_calls = {r.get('agent') for r in invocations}
    planned_agents = {t.get('agent') for t in tasks}
    add('required_actual_agents', 'integration', set(rule.get('required_agents', [])) <= actual_calls,
        rule.get('required_agents', []), sorted(actual_calls))
    add('allowed_agents', 'integration', (planned_agents | actual_calls) <= set(rule.get('allowed_agents', AGENTS)),
        rule.get('allowed_agents', sorted(AGENTS)), sorted(planned_agents | actual_calls))
    ids = [identity(r.get('input')) for r in invocations]
    runs = [i[1] for i in ids]
    add('unique_dispatch_runs', 'integration', len(runs) == len(set(runs)) and all(isinstance(r, str) and r for r in runs))
    if 'min_distinct_tasks' in rule:
        counts = {agent: len({obj(r.get('input')).get('task_id') for r in invocations if r.get('agent') == agent}) for agent in rule['min_distinct_tasks']}
        add('distinct_dispatched_tasks', 'integration', all(counts[a] >= n for a, n in rule['min_distinct_tasks'].items()), rule['min_distinct_tasks'], counts)
    bad = []
    observed_edges = set()
    # A predecessor can be reused only from actual current State or an earlier
    # recorded invocation. A current task may have been expanded/replaced later.
    known_runs = {identity(r.get('output')): r.get('agent') for r in invocations if isinstance(r.get('output'), dict)}
    for tid, out in results.items():
        if tid in by_id:
            known_runs[identity(out)] = by_id[tid]['agent']
    for call in invocations:
        payload, output = obj(call.get('input')), call.get('output')
        tid, run, revision, sid = identity(payload)
        if not tid or not run or type(revision) is not int or not isinstance(payload.get('profile_view'), dict):
            bad.append('invalid_input:' + str(tid))
        if isinstance(output, dict) and identity(output) != identity(payload):
            bad.append('output_identity:' + str(tid))
        if output is None and not call.get('error_type'):
            bad.append('missing_observation:' + str(tid))
        for dep_id, upstream in obj(payload.get('upstream_results')).items():
            dep = obj(upstream)
            if (dep.get('task_id') != dep_id or dep.get('status') != 'completed' or dep.get('plan_revision') != revision
                    or dep.get('scenario_id') not in (None, sid) or not dep.get('run_id') or obj(dep.get('data')).get('partial_calculation')):
                bad.append('upstream_identity:' + str(tid))
            agent = known_runs.get(identity(dep))
            if agent:
                observed_edges.add((agent, call['agent']))
        task = by_id.get(tid)
        if task and task.get('run_id') == run and revision == plan.get('revision'):
            if task.get('scenario_id') != sid or task.get('agent') != call.get('agent') or set(obj(payload.get('upstream_results'))) != set(task.get('depends_on', [])):
                bad.append('dispatch_plan_mismatch:' + str(tid))
    add('actual_dispatch_contract', 'integration', not bad, actual=bad)
    if 'dependencies' in rule:
        add('actual_dependency_edges', 'integration', set(map(tuple, rule['dependencies'])) <= observed_edges,
            rule['dependencies'], sorted([list(e) for e in observed_edges]))

    diag = obj(report.get('fallback')) if report.get('fallback_attempted') else obj(report.get('composition'))
    accepted = set(diag.get('accepted_task_ids') or [])
    accepted_agents = {by_id[t]['agent'] for t in accepted if t in by_id}
    invalid_accepted = []
    for tid in accepted:
        t, out, review = obj(by_id.get(tid)), obj(results.get(tid)), obj(reviews.get(tid))
        if (not t or not out or t.get('status') != 'completed' or out.get('status') != 'completed'
                or identity(out) != (tid, t.get('run_id'), plan.get('revision'), t.get('scenario_id'))
                or review.get('target_run_id') != t.get('run_id') or obj(review.get('acceptance')).get('status') != 'passed'
                or any(d not in accepted for d in t.get('depends_on', []))):
            invalid_accepted.append(tid)
    add('advice_only_current_accepted', 'integration', not invalid_accepted, actual=invalid_accepted)
    if status in SUCCESS:
        add('rendered_advice_identity', 'integration', bool(obj(state.get('final_advice')).get('advice_id'))
            and response.get('advice_id') == obj(state.get('final_advice')).get('advice_id'))
    bindings = report.get('advice_template_bindings')
    if isinstance(bindings, dict):
        add('scoped_advice_binding_identity', 'integration', bindings.get('consultation_id') == state.get('consultation_id')
            and bindings.get('turn_id') == state.get('turn_id') and bindings.get('plan_revision') == plan.get('revision')
            and all(bool(b.get('template_id')) and bool(b.get('task_ids'))
                    and all(tid in by_id and by_id[tid].get('scenario_id') == b.get('scenario_id') for tid in b['task_ids'])
                    for b in rows(bindings.get('bindings'))))
    add('required_accepted_agents', 'outcomes', set(rule.get('accepted_agents', [])) <= accepted_agents,
        rule.get('accepted_agents', []), sorted(accepted_agents))
    add('forbidden_accepted_agents', 'outcomes', not set(rule.get('forbidden_accepted_agents', [])) & accepted_agents)
    if 'branch_ids' in rule:
        add('branch_ids', 'integration', branch_ids == set(rule['branch_ids']), rule['branch_ids'], sorted(branch_ids, key=str))
    if 'metrics' in rule:
        actual_metrics = [{'name': m.get('name'), 'value': m.get('value'), 'unit': m.get('unit'), 'scenario_id': results[t].get('scenario_id')}
                          for t in accepted if t in results for m in rows(obj(results[t].get('data')).get('metrics')) if isinstance(m, dict)]
        delivered_metrics = [m for section in rows(response.get('sections')) for m in rows(section.get('metrics')) if isinstance(m, dict)]
        for i, metric in enumerate(rule['metrics']):
            def matches(a):
                return all(a.get(k) == v for k, v in metric.items()) and type(a.get('value')) in (int, float)
            add(f'accepted_metric_{i+1}', 'outcomes', any(matches(a) for a in actual_metrics), metric, actual_metrics)
            add(f'delivered_metric_{i+1}', 'outcomes', any(matches(a) and a.get('source_task_id') in accepted
                and a.get('source_run_id') == obj(results.get(a.get('source_task_id'))).get('run_id')
                and a.get('plan_revision') == plan.get('revision') for a in delivered_metrics), metric,
                [{k: a.get(k) for k in metric} for a in delivered_metrics])
    for kind, key in (('facts_agents', 'facts'), ('candidate_agents', 'candidates')):
        if kind in rule:
            observed = {by_id[t]['agent'] for t in accepted if t in results and t in by_id and any(
                isinstance(r, dict) and (key != 'facts' or r.get('status') == 'verified') for r in rows(obj(results[t].get('data')).get(key)))}
            add(kind, 'outcomes', set(rule[kind]) <= observed, rule[kind], sorted(observed))
    if 'candidate_agents' in rule:
        delivered = set()
        for card in rows(response.get('candidate_cards')):
            ref = obj(card.get('ref'))
            tid = ref.get('source_task_id')
            if tid in accepted and tid in by_id and by_id[tid].get('agent') == card.get('agent'):
                delivered.add(card['agent'])
        add('candidate_cards_delivered', 'outcomes', set(rule['candidate_agents']) <= delivered,
            rule['candidate_agents'], sorted(delivered))

    if 'question_fields' in rule:
        add('required_question_fields', 'integration', set(rule['question_fields']) <= fields, rule['question_fields'], sorted(fields))
    if 'no_question_fields' in rule:
        add('no_redundant_questions', 'integration', not set(rule['no_question_fields']) & fields, rule['no_question_fields'], sorted(fields))
    if 'profile_calls' in rule:
        add('profile_context_calls', 'integration', len(wires) in rule['profile_calls'], rule['profile_calls'], len(wires))
    wire_ok = True
    request_ids = []
    for wire in wires:
        req, res = obj(wire.get('request')), obj(wire.get('response'))
        request_ids.append(req.get('request_id'))
        if (req.get('contract_version') != 'profile.prepare_context.v1' or req.get('operation') != 'prepare_context'
                or req.get('turn_id') != state.get('turn_id') or req.get('consultation_id') != state.get('consultation_id')
                or any(k in req for k in ('user_id', 'authenticated_user_id', 'allow_save'))
                or not req.get('request_id') or not res or any(res.get(k) != req.get(k) for k in ('contract_version', 'request_id', 'consultation_id', 'turn_id'))
                or res.get('profile_updates') != []):
            wire_ok = False
    add('profile_wire_identity_no_write', 'integration', wire_ok and len(set(request_ids)) == len(request_ids))
    add('no_persist_proposals', 'integration', not state.get('basic_profile_changes') and not state.get('financial_profile_changes'))
    if 'same_consultation' in rule:
        add('session_identity', 'integration', bool(previous) and ((previous['state'].get('consultation_id') == state.get('consultation_id')) == rule['same_consultation'])
            and previous['state'].get('turn_id') != state.get('turn_id'))
    if rule.get('no_reclassification'):
        # Actual budget events, not inference from a reused template ID.
        decision_events = [e for e in rows(obj(turn.get('budget')).get('events')) if str(e.get('name', '')).startswith('llm.') and 'decision' in str(e.get('name', '')).lower()]
        add('no_budgeted_decision_on_resume', 'integration', not decision_events, actual=decision_events)
    if 'fault_required' in rule:
        add('fault_exercised', 'integration', any(r.get('fault_injected') is True for r in invocations) == rule['fault_required'])
    retry = Counter(r.get('reason') for r in rows(report.get('replans')))
    add('bounded_recovery', 'integration', all(n <= 1 for n in retry.values()) and report.get('advice_attempts', 0) <= 2 and stages.count('safe_fallback') <= 1,
        actual={'replans': dict(retry), 'advice_attempts': report.get('advice_attempts', 0), 'safe_fallback': stages.count('safe_fallback')})
    budget = obj(turn.get('budget'))
    add('recorded_budget_limit', 'integration', type(budget.get('llm_calls')) is int and type(budget.get('max_llm_calls')) is int and 0 <= budget['llm_calls'] <= budget['max_llm_calls'], actual=budget.get('llm_calls'))
    planner = turn.get('planner_observations', [])
    if planner:
        add('search_planner_budget_accounted', 'integration', all(r['http_attempts'] <= r['budget_reservations'] for r in planner), actual=planner)
        add('search_planner_no_shared_execution', 'integration', not any(r['shared_overlap'] for r in planner), actual=planner)
    else:
        checks.append(na('search_planner_budget_accounted', 'integration', 'No AutoPlanner invocation observed.'))
        checks.append(na('search_planner_no_shared_execution', 'integration', 'No AutoPlanner invocation observed.'))
    return checks
