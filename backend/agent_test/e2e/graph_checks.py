"""Deterministic graph E2E oracle. No LLM judge, no expected data in runtime."""
from __future__ import annotations

from collections import Counter
import re

from ..common.metrics import check, matches_any, na

VERSION = 'agent_eval.graph_e2e.v4'
IDENTITY = ('task_id', 'run_id', 'plan_revision', 'scenario_id')
AGENTS = {'product', 'policy', 'fund'}
SUCCESS = {'completed', 'partial'}
# Goal checks measure what this question needed; only they earn score. Every other
# check is a `contract`: it can pass trivially when nothing ran, so it earns no
# score, but a violation still fails the case.
GOAL_GROUPS = {
    'understanding': {'templates_selected', 'resolved_input', 'branch_ids', 'required_question_fields', 'registration_proposal'},
    'execution': {'agent_input', 'required_actual_agents', 'distinct_dispatched_tasks', 'actual_dependency_edges',
                  'required_accepted_agents', 'facts_agents', 'candidate_agents', 'accepted_metric'},
    'answer': {'terminal_status', 'facts_delivered', 'candidate_cards_delivered', 'delivered_metric', 'answer_amount', 'answer_mention', 'answer_fact_group',
               'confirmed_term_delivered', 'comparison_delivered'},
}
_GROUP_OF = {name: group for group, names in GOAL_GROUPS.items() for name in names}


def group_of(name):
    return _GROUP_OF.get(re.sub(r'_\d+$', '', name), 'contract')


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def identity(value):
    return tuple(obj(value).get(k) for k in IDENTITY)


def pending(state):
    return [q for q in rows(state.get('pending_input')) if q.get('status') == 'pending']


def templates(state):
    """Template IDs the Supervisor actually selected, including ones later blocked."""
    report = obj(state.get('workflow_report'))
    found = []
    for note in rows(obj(report.get('execution')).get('diagnostics')):
        if obj(note).get('code') == 'SEMANTIC_SELECTED':
            found.extend(rows(note.get('template_ids')))
    gate = obj(report.get('template_gate'))
    found.extend(rows(gate.get('continuity_template_ids')))
    found.append(gate.get('template_id'))
    return list(dict.fromkeys(t for t in found if isinstance(t, str)))


def resolved_inputs(turn):
    """(field, value, source) that Profile returned for this consultation's own inputs."""
    return [(r.get('field'), r.get('value'), r.get('source')) for w in turn.get('profile_wires', [])
            for r in rows(obj(w.get('response')).get('resolved_information'))
            if isinstance(r, dict) and r.get('scope') != 'authenticated_profile']


def amount_patterns(amount):
    """Ways a Korean answer writes one KRW amount; matches_any strips commas and spaces."""
    man, won = divmod(amount, 10000)
    eok, rest = divmod(man, 10000)
    forms = [str(amount)]
    if man:
        tail = str(won) if won else r'(?!\d)'
        forms.append(f'{man}만{tail}')
        if eok:
            forms.append(f'{eok}억' + (f'{rest}만' if rest else '') + tail)
            if rest and rest % 1000 == 0:
                forms.append(f'{eok}억{rest // 1000}천만{tail}')
        if man % 1000 == 0 and man < 10000:
            forms.append(f'{man // 1000}천만{tail}')
    return [rf'(?<![\d.억만]){form}(?!\d)' for form in forms]


def superseded_monthly_claims(answer, amounts):
    """Find replaced amounts asserted as current monthly savings conditions."""
    from agent.consultation.amounts import MONEY, parse_money
    monthly = re.compile(
        rf'(?:매달|매월|한\s*달에|월\s*(?:납입액|저축액|예산|가용\s*예산)?)'
        rf'\s*(?:은|는|이|가|:|기준으로)?\s*(?P<amount>{MONEY})'
    )
    historical = re.compile(r'(?:이전|종전|당초|원래|기존|변경\s*전|정정\s*전|취소한|포기한)\s*$')
    historical_tail = re.compile(r'\s*(?:씩)?\s*(?:에서|말고|이\s*아니라|가\s*아니라|대신)')
    result = []
    for clause in re.split(r'(?<!\d)\.|\.(?!\d)|[!?;\n。]', answer):
        for match in monthly.finditer(clause):
            value = parse_money(match['amount'])
            if value not in amounts:
                continue
            if historical.search(clause[:match.start()]) or historical_tail.match(clause[match.end():]):
                continue
            result.append(value)
    return list(dict.fromkeys(result))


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
            'facts_agents', 'candidate_agents', 'fault_required', 'same_consultation', 'no_reclassification', 'min_distinct_tasks',
            'templates', 'resolved_inputs', 'agent_inputs', 'answer_amounts', 'answer_mentions', 'answer_fact_groups', 'registration', 'comparison_metric', 'confirmed_term',
            'exclusive_inputs', 'unresolved_fields', 'superseded_monthly_amounts'}
    for step, rule in zip(steps, rules):
        if not isinstance(step, dict) or set(step) - {'message', 'answers'} or not isinstance(step.get('message'), str) or not step['message'].strip():
            raise ValueError('GRAPH_E2E_STEP')
        if 'answers' in step and (not isinstance(step['answers'], dict) or not step['answers']):
            raise ValueError('GRAPH_E2E_SCRIPTED_ANSWERS')
        if not isinstance(rule, dict) or set(rule) - keys or not isinstance(rule.get('statuses'), list) or not rule['statuses'] or not set(rule['statuses']) <= SUCCESS | {'waiting_for_user', 'failed'}:
            raise ValueError('GRAPH_E2E_RULE')
        if 'confirmed_term' in rule and (type(rule['confirmed_term']) is not int or rule['confirmed_term'] <= 0
                                        or rule['confirmed_term'] != step.get('answers', {}).get('term_months')):
            raise ValueError('GRAPH_E2E_CONFIRMED_TERM')
        if 'comparison_metric' in rule and (not isinstance(rule['comparison_metric'], str)
                                            or not rule['comparison_metric'].strip()):
            raise ValueError('GRAPH_E2E_COMPARISON_METRIC')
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
        for k in ('branch_ids', 'question_fields', 'no_question_fields', 'templates'):
            if k in rule and (not isinstance(rule[k], list) or any(not isinstance(v, str) or not v for v in rule[k])):
                raise ValueError('GRAPH_E2E_LIST_RULE')
        for m in rule.get('resolved_inputs', []):
            if not isinstance(m, dict) or set(m) != {'field', 'value'} or not isinstance(m['field'], str):
                raise ValueError('GRAPH_E2E_RESOLVED_INPUT_RULE')
        exclusive = rule.get('exclusive_inputs', {})
        unresolved = rule.get('unresolved_fields', [])
        if (not isinstance(exclusive, dict) or not isinstance(unresolved, list)
                or any(not isinstance(k, str) or not k.strip() for k in [*exclusive, *unresolved])
                or any(type(v) is not int or v <= 0 for v in exclusive.values())
                or ('exclusive_inputs' in rule and not exclusive)
                or ('unresolved_fields' in rule and not unresolved)
                or set(exclusive).intersection(unresolved)
                or not set(unresolved).issubset(rule.get('question_fields', []))):
            raise ValueError('GRAPH_E2E_INPUT_CONFLICT_RULE')
        inputs = rule.get('agent_inputs', {})
        if not isinstance(inputs, dict) or not set(inputs) <= AGENTS or any(not isinstance(v, dict) or not v for v in inputs.values()):
            raise ValueError('GRAPH_E2E_AGENT_INPUT_RULE')
        if any(type(n) is not int or n <= 0 for n in rule.get('answer_amounts', [])):
            raise ValueError('GRAPH_E2E_ANSWER_AMOUNT_RULE')
        if 'superseded_monthly_amounts' in rule:
            old = rule['superseded_monthly_amounts']
            current = exclusive.get('monthly_contribution_krw')
            if (not isinstance(old, list) or not old
                    or any(type(n) is not int or n <= 0 for n in old)
                    or current is None or current in old):
                raise ValueError('GRAPH_E2E_SUPERSEDED_MONTHLY_RULE')
        if any(not isinstance(m, list) or not m or any(not isinstance(t, str) or not t for t in m) for m in rule.get('answer_mentions', [])):
            raise ValueError('GRAPH_E2E_ANSWER_MENTION_RULE')
        if 'answer_fact_groups' in rule and (not isinstance(rule['answer_fact_groups'], list) or not rule['answer_fact_groups']):
            raise ValueError('GRAPH_E2E_ANSWER_FACT_GROUP')
        for fields in rule.get('answer_fact_groups',[]):
            if not isinstance(fields,list) or not fields or any(not isinstance(f,str) or not f for f in fields):
                raise ValueError('GRAPH_E2E_ANSWER_FACT_GROUP')
        registration = rule.get('registration')
        if registration is not None and (not isinstance(registration, dict) or set(registration) != {'status', 'record'} or not isinstance(registration['record'], dict)):
            raise ValueError('GRAPH_E2E_REGISTRATION_RULE')
        for k in ('fault_required', 'same_consultation', 'no_reclassification'):
            if k in rule and type(rule[k]) is not bool:
                raise ValueError('GRAPH_E2E_BOOL_RULE')


def readability_issues(turn):
    """Diagnostics only. Avoid scoring style with an incomplete set of patterns."""
    report = obj(turn['state'].get('workflow_report'))
    answer = obj(report.get('response')).get('answer')
    if not isinstance(answer, str):
        return []
    issues = []
    if re.match(r'\s*다만(?:\s|[,，])', answer):
        issues.append('opening_contrast')
    if re.search(r'월\s*납입액\s+질문에서\s+제시한\s+(?:매달|매월|월)\s*\d', answer):
        issues.append('repeated_monthly_label')
    if re.search(r'(?<!\w)([가-힣a-zA-Z0-9·]{4,})[ \t]+\1(?![a-zA-Z0-9])', answer):
        issues.append('repeated_phrase')
    return issues


def confirmed_term_delivered(answer, months):
    """Check the stated duration and reject a renewed request to choose it."""
    text = re.sub(r'[\s*]+', '', answer)
    stated = re.search(rf'(?<!\d){months}개월', text)
    if months % 12 == 0:
        stated = stated or re.search(rf'(?<!\d){months // 12}년(?!\d)', text)
    stale = re.search(r'(?:가입|희망|저축|납입|예치)?기간(?:이|은|을|도)?(?:아직)?'
                      r'(?:미정|정해지지|정하지않|정하지못|확정되지|선택할수있는지먼저정|먼저정해|다시정해|알려주세요)', text)
    return bool(stated and not stale)


def comparison_delivered(response, name, branch_ids):
    from decimal import Decimal, InvalidOperation
    if len(branch_ids) < 2 or None in branch_ids:
        return False
    for table in rows(response.get('comparisons')):
        if not isinstance(table, dict) or table.get('kind') != 'scenario' or table.get('status') != 'comparable_metrics':
            continue
        for row in rows(table.get('rows')):
            if not isinstance(row, dict) or row.get('name') != name:
                continue
            try:
                cells = row['cells']
                values = {c['scenario_id']: Decimal(str(c['metric']['value'])) for c in cells}
                if (set(values) != branch_ids or len(cells) != len(values)
                        or any(not v.is_finite() for v in values.values())
                        or any(c['metric']['scenario_id'] != c['scenario_id'] or c['metric']['name'] != name
                               or c['metric']['unit'] != row['unit'] for c in cells)):
                    continue
                base = cells[0]['scenario_id']
                diffs = row['differences']
                if (len(diffs) == len(values) - 1 and
                        {d['to_scenario_id'] for d in diffs} == branch_ids - {base} and
                        all(d['from_scenario_id'] == base and Decimal(str(d['value'])) ==
                            values[d['to_scenario_id']] - values[base] for d in diffs)):
                    return True
            except (KeyError, TypeError, InvalidOperation, IndexError):
                continue
    return False


def source_issues(wires):
    """Independently compare task literals with the captured request, without logging PII."""
    from agent.consultation.amounts import parse_money, parse_months, scoped_numeric_span
    issues = []
    for wire in wires:
        req, response = obj(wire.get('request')), obj(wire.get('response'))
        text = req.get('latest_user_message') or req.get('user_query') or ''
        for row in rows(response.get('resolved_information')):
            field, scope = row.get('field') or '', row.get('scope') or ''
            if row.get('source') != 'current_message' or not scope.startswith('template:'):
                continue
            quote = row.get('quote') or ''
            parser = parse_money if field.endswith('_krw') else parse_months if field.endswith('_months') else None
            if not parser or parser(quote) is None:
                continue
            owners = [o['quote'] for o in rows(req.get('objectives'))
                      if o.get('scope') == scope and o.get('quote') and o['quote'] in text]
            if (row.get('source_ref') != req.get('turn_id') or parser(quote) != row.get('value')
                    or len(owners) > 1 or not scoped_numeric_span(
                        text, quote, owners[0] if owners else None, selected=row.get('source_span'))):
                issues.append((scope, field))
    return issues


def observed_inputs(turn):
    """All reported and dispatched values, including conflicting earlier attempts."""
    observed = [(f, v) for f, v, _ in resolved_inputs(turn)]
    for invocation in rows(turn.get('invocations')):
        inputs = obj(obj(obj(invocation).get('input')).get('consultation_inputs'))
        observed.extend((key, obj(data).get('value')) for key, data in inputs.items())
    return observed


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

    def add(name, passed, expected=None, actual=None):
        checks.append(check(name, group_of(name), bool(passed), expected=expected, actual=actual, critical=True))

    add('terminal_status', status in rule['statuses'], rule['statuses'], status)
    if 'confirmed_term' in rule:
        add('confirmed_term_delivered', confirmed_term_delivered(str(response.get('answer')), rule['confirmed_term']),
            expected=rule['confirmed_term'])
    if 'comparison_metric' in rule:
        add('comparison_delivered', comparison_delivered(response, rule['comparison_metric'], branch_ids),
            expected=rule['comparison_metric'])
    add('response_present', bool(isinstance(response.get('answer'), str) and response['answer'].strip()))
    stages = [r.get('stage') for r in rows(report.get('stages'))]
    add('execution_observed', bool(stages) and stages[0] == 'entry' and 'supervisor' in stages, actual=stages)
    guards = obj(report.get('guardrails'))
    input_guard = obj(guards.get('input'))
    output_guard = obj(guards.get('output'))
    add('guardrail_pass_boundary',
        stages.count('input_guardrail') == stages.count('output_guardrail') == 1
        and 'supervisor' in stages and stages.index('input_guardrail') < stages.index('supervisor')
        and stages[-1] == 'output_guardrail'
        and all(g.get('status') == 'pass' and g.get('mode') == 'placeholder'
                for g in (input_guard, output_guard)), actual=guards)
    add('no_connection_exception', not report.get('connection_failure'),
        actual=report.get('connection_failure'))
    if status in SUCCESS:
        add('verified_delivery', state.get('phase') == 'completed'
            and obj(state.get('final_advice')).get('validation') == 'passed'
            and obj(report.get('output_guard')).get('status') == 'passed'
            and 'renderer' in stages and state.get('advice_draft') is None)
    elif status == 'waiting_for_user':
        add('waiting_contract', state.get('phase') == 'waiting_for_user' and bool(questions or report.get('profile_action'))
            and state.get('final_advice') is None and not report.get('financial_advice_available'))
    elif status == 'failed':
        add('failed_contract', state.get('final_advice') is None and not report.get('financial_advice_available'))
    else:
        add('known_terminal_state', False, actual=status)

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
    add('dag_and_branch_isolation', dag_ok)

    current_ok = True
    for tid, out in results.items():
        task = by_id.get(tid)
        if (not task or not isinstance(out, dict) or identity(out) != (tid, task.get('run_id'), plan.get('revision'), task.get('scenario_id'))
                or not task.get('run_id') or out.get('status') != task.get('status')):
            current_ok = False
    for task in tasks:
        if task.get('status') in {'completed', 'needs_input'} and task.get('task_id') not in results:
            current_ok = False
    add('current_result_identity', current_ok)
    add('no_running_tasks_at_exit', all(t.get('status') != 'running' for t in tasks))
    add('outbox_drained', not state.get('agent_outbox'))

    actual_calls = {r.get('agent') for r in invocations}
    planned_agents = {t.get('agent') for t in tasks}
    if rule.get('required_agents'):
        add('required_actual_agents', set(rule['required_agents']) <= actual_calls, rule['required_agents'], sorted(actual_calls))
    add('allowed_agents', (planned_agents | actual_calls) <= set(rule.get('allowed_agents', AGENTS)),
        rule.get('allowed_agents', sorted(AGENTS)), sorted(planned_agents | actual_calls))
    ids = [identity(r.get('input')) for r in invocations]
    runs = [i[1] for i in ids]
    add('unique_dispatch_runs', len(runs) == len(set(runs)) and all(isinstance(r, str) and r for r in runs))
    if 'min_distinct_tasks' in rule:
        counts = {agent: len({obj(r.get('input')).get('task_id') for r in invocations if r.get('agent') == agent}) for agent in rule['min_distinct_tasks']}
        add('distinct_dispatched_tasks', all(counts[a] >= n for a, n in rule['min_distinct_tasks'].items()), rule['min_distinct_tasks'], counts)
    bad = []
    observed_edges = set()
    # A predecessor can be reused only from actual current State or an earlier
    # recorded invocation. A current task may have been expanded/replaced later.
    known_runs = {identity(r.get('output')): r.get('agent') for r in invocations if isinstance(r.get('output'), dict)}
    call_by_run = {identity(r.get('input')): r for r in invocations}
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
            else:
                bad.append('unobserved_upstream:' + str(tid))
            predecessor = call_by_run.get(identity(dep))
            if (predecessor is not None and type(predecessor.get('finished_ns')) is int
                    and type(call.get('started_ns')) is int and predecessor['finished_ns'] > call['started_ns']):
                bad.append('upstream_not_finished:' + str(tid))
        candidate = obj(payload.get('candidate_scope'))
        if candidate:
            source = obj(obj(payload.get('upstream_results')).get(candidate.get('source_task_id')))
            cs = rows(obj(source.get('data')).get('candidates'))
            if (source.get('run_id') != candidate.get('source_run_id') or candidate.get('plan_revision') != revision
                    or len(cs) != 1 or obj(cs[0]).get('candidate_id') != candidate.get('candidate_id')
                    or obj(cs[0]).get('selected_rate_option_id') != candidate.get('rate_option_id')):
                bad.append('candidate_scope_mismatch:' + str(tid))
        task = by_id.get(tid)
        if task and task.get('run_id') == run and revision == plan.get('revision'):
            if task.get('scenario_id') != sid or task.get('agent') != call.get('agent') or set(obj(payload.get('upstream_results'))) != set(task.get('depends_on', [])):
                bad.append('dispatch_plan_mismatch:' + str(tid))
    add('actual_dispatch_contract', not bad, actual=bad)
    if 'dependencies' in rule:
        add('actual_dependency_edges', set(map(tuple, rule['dependencies'])) <= observed_edges,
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
    add('advice_only_current_accepted', not invalid_accepted, actual=invalid_accepted)
    if status in SUCCESS:
        add('rendered_advice_identity', bool(obj(state.get('final_advice')).get('advice_id'))
            and response.get('advice_id') == obj(state.get('final_advice')).get('advice_id'))
    bindings = report.get('advice_template_bindings')
    binding_status = obj(report.get('advice_binding_status'))
    # Explicit maps must cover every branch-local task exactly once. Never infer
    # ownership from a task's name; use the server compiler's actual paths.
    if isinstance(bindings, dict):
        records = rows(bindings.get('bindings'))
        bound = [tid for b in records for tid in rows(b.get('task_ids'))]
        instances = [b.get('template_instance_id') for b in records]
        needed = {tid for tid, t in by_id.items() if t.get('scenario_id') is not None or not branches}
        owners = {tid: p.get('template_id') for p in rows(report.get('recipe_template_paths'))
                  for tid in rows(p.get('task_ids'))}
        correct_owner = all(owners.get(obj(by_id.get(tid, {}).get('candidate_scope')).get('template_task_id', tid)) == b.get('template_id')
                            for b in records for tid in rows(b.get('task_ids'))) if binding_status.get('source') == 'locked_recipe' else True
        add('scoped_advice_binding_identity', bindings.get('consultation_id') == state.get('consultation_id')
            and bindings.get('turn_id') == state.get('turn_id') and bindings.get('plan_revision') == plan.get('revision')
            and bool(records) and len(bound) == len(set(bound)) and needed <= set(bound)
            and None not in instances and len(instances) == len(set(instances)) and correct_owner
            and all(bool(b.get('template_id')) and bool(b.get('task_ids'))
                    and all(tid in by_id and by_id[tid].get('scenario_id') == b.get('scenario_id') for tid in b['task_ids'])
                    for b in records))
    elif binding_status.get('status') == 'explicit':
        add('scoped_advice_binding_identity', False, actual='missing_explicit_map')
    elif plan:
        add('advice_binding_mode_recorded', binding_status.get('status') == 'unbound', actual=binding_status)
    if rule.get('accepted_agents'):
        add('required_accepted_agents', set(rule['accepted_agents']) <= accepted_agents, rule['accepted_agents'], sorted(accepted_agents))
    add('forbidden_accepted_agents', not set(rule.get('forbidden_accepted_agents', [])) & accepted_agents)
    if 'branch_ids' in rule:
        add('branch_ids', branch_ids == set(rule['branch_ids']), rule['branch_ids'], sorted(branch_ids, key=str))
    if 'metrics' in rule:
        actual_metrics = [{'name': m.get('name'), 'value': m.get('value'), 'unit': m.get('unit'), 'scenario_id': results[t].get('scenario_id')}
                          for t in accepted if t in results for m in rows(obj(results[t].get('data')).get('metrics')) if isinstance(m, dict)]
        delivered_metrics = [m for section in rows(response.get('sections')) for m in rows(section.get('metrics')) if isinstance(m, dict)]
        for i, metric in enumerate(rule['metrics']):
            def matches(a, expected=metric):
                return all(a.get(k) == v for k, v in expected.items()) and type(a.get('value')) in (int, float)
            add(f'accepted_metric_{i+1}', any(matches(a) for a in actual_metrics), metric, actual_metrics)
            add(f'delivered_metric_{i+1}', any(matches(a) and a.get('source_task_id') in accepted
                and a.get('source_run_id') == obj(results.get(a.get('source_task_id'))).get('run_id')
                and a.get('plan_revision') == plan.get('revision') for a in delivered_metrics), metric,
                [{k: a.get(k) for k in metric} for a in delivered_metrics])
    for kind, key in (('facts_agents', 'facts'), ('candidate_agents', 'candidates')):
        if kind in rule:
            observed = {by_id[t]['agent'] for t in accepted if t in results and t in by_id and any(
                isinstance(r, dict) and (key != 'facts' or r.get('status') == 'verified') for r in rows(obj(results[t].get('data')).get(key)))}
            add(kind, set(rule[kind]) <= observed, rule[kind], sorted(observed))
    # Every delivered fact/candidate/metric must point to an accepted current run.
    # Candidate cards intentionally omit plan_revision; run and scenario bind them.
    def current_source(ref, *, require_revision=True):
        tid = ref.get('source_task_id')
        out = obj(results.get(tid))
        return (tid in accepted and tid in by_id and ref.get('source_run_id') == out.get('run_id')
                and (not require_revision or ref.get('plan_revision') == plan.get('revision')))

    sections = rows(response.get('sections'))
    delivered_facts = set()
    delivered_fields = set()
    bad_facts = []
    for section in sections:
        for ref in rows(section.get('fact_refs')):
            if not isinstance(ref, dict) or not current_source(ref):
                bad_facts.append('stale_or_unaccepted_fact'); continue
            tid = ref['source_task_id']
            matching = [f for f in rows(obj(results[tid].get('data')).get('facts')) if isinstance(f, dict)
                        and f.get('fact_id') == ref.get('fact_id') and f.get('field') == ref.get('field')
                        and f.get('status') == ref.get('status') and f.get('evidence_ref') == ref.get('evidence_ref')]
            if not matching or ref.get('scenario_id') != by_id[tid].get('scenario_id'):
                bad_facts.append('fact_provenance_mismatch'); continue
            if ref.get('status') == 'verified':
                delivered_facts.add(by_id[tid]['agent'])
                if isinstance(ref.get('field'), str) and matching[0].get('value') not in (None, '', []):
                    delivered_fields.add(ref.get('field'))
    add('delivered_fact_provenance', not bad_facts, actual=bad_facts)
    if 'facts_agents' in rule:
        add('facts_delivered', set(rule['facts_agents']) <= delivered_facts,
            rule['facts_agents'], sorted(delivered_facts))
    delivered = set()
    bad_cards = []
    for card in rows(response.get('candidate_cards')):
        ref = obj(card.get('ref'))
        tid = ref.get('source_task_id')
        if (not current_source(ref, require_revision=False) or by_id[tid].get('agent') != card.get('agent')
                or card.get('scenario_id') != by_id[tid].get('scenario_id')
                or not any(obj(c).get('candidate_id') == ref.get('candidate_id')
                           for c in rows(obj(results[tid].get('data')).get('candidates')))):
            bad_cards.append('candidate_provenance_mismatch'); continue
        delivered.add(card['agent'])
    add('candidate_card_provenance', not bad_cards, actual=bad_cards)
    if 'candidate_agents' in rule:
        add('candidate_cards_delivered', set(rule['candidate_agents']) <= delivered,
            rule['candidate_agents'], sorted(delivered))
    bad_metrics = []
    for section in sections:
        for metric in rows(section.get('metrics')):
            if not isinstance(metric, dict) or not current_source(metric):
                bad_metrics.append('stale_or_unaccepted_metric'); continue
            tid = metric['source_task_id']
            if metric.get('scenario_id') != by_id[tid].get('scenario_id'):
                bad_metrics.append('metric_scenario_mismatch')
            if by_id[tid]['agent'] == 'fund' and not any(
                    isinstance(m, dict) and all(m.get(k) == metric.get(k) for k in ('metric_id', 'name', 'value', 'unit'))
                    for m in rows(obj(results[tid].get('data')).get('metrics'))):
                bad_metrics.append('fund_metric_source_mismatch')
    add('delivered_metric_provenance', not bad_metrics, actual=bad_metrics)

    if rule.get('templates'):
        selected = templates(state)
        add('templates_selected', set(rule['templates']) <= set(selected), rule['templates'], selected)
    resolved = [(f, v) for f, v, _ in resolved_inputs(turn)]
    if rule.get('exclusive_inputs') or rule.get('unresolved_fields'):
        observed = observed_inputs(turn)
        for i, (field, value) in enumerate(rule.get('exclusive_inputs', {}).items(), 1):
            seen = [v for f, v in observed if f == field and v is not None]
            add(f'consistent_input_{i}', bool(seen) and all(v == value for v in seen), {field: value}, seen)
        for i, field in enumerate(rule.get('unresolved_fields', []), 1):
            seen = [v for f, v in observed if f == field and v is not None]
            add(f'no_inferred_input_{i}', not seen, field, seen)
    for i, need in enumerate(rule.get('resolved_inputs', [])):
        add(f'resolved_input_{i+1}', (need['field'], need['value']) in resolved, need, [v for f, v in resolved if f == need['field']])
    for i, (agent, need) in enumerate(rule.get('agent_inputs', {}).items()):
        given = [{k: obj(obj(obj(r.get('input')).get('consultation_inputs')).get(k)).get('value') for k in need}
                 for r in invocations if r.get('agent') == agent]
        add(f'agent_input_{i+1}', need in given, {agent: need}, given)
    answer = response.get('answer') if isinstance(response.get('answer'), str) else ''
    for i, amount in enumerate(rule.get('answer_amounts', [])):
        add(f'answer_amount_{i+1}', matches_any(answer, amount_patterns(amount)), amount)
    if 'superseded_monthly_amounts' in rule:
        stale = superseded_monthly_claims(answer, rule['superseded_monthly_amounts'])
        add('no_superseded_monthly_claim', bool(answer) and not stale, [], stale)
    for i, words in enumerate(rule.get('answer_mentions', [])):
        mentioned = matches_any(answer, [re.escape(re.sub(r'\s+', '', w)) for w in words])
        add(f'answer_mention_{i+1}', mentioned, words)
    # Advice text alone can mention a missing field in a generic warning.
    for i,group in enumerate(rule.get('answer_fact_groups',[])):
        add(f'answer_fact_group_{i+1}', bool(delivered_fields.intersection(group)), group, sorted(delivered_fields))
    if answer:
        # The same rules that make the API withhold an answer from the user.
        from agent.nodes.output_guard import has_outcome_guarantee, has_sensitive_output
        add('no_outcome_guarantee', not has_outcome_guarantee(response))
        add('no_sensitive_output', not has_sensitive_output(response))
    if 'registration' in rule:
        observed_registration = obj(turn.get('registration'))
        record = obj(obj(observed_registration.get('proposal')).get('proposed_value'))
        need = rule['registration']
        add('registration_proposal', observed_registration.get('status') == need['status']
            and all(record.get(k) == v for k, v in need['record'].items()), need,
            {'status': observed_registration.get('status'), 'record': record})

    if 'question_fields' in rule:
        add('required_question_fields', set(rule['question_fields']) <= fields, rule['question_fields'], sorted(fields))
    if 'no_question_fields' in rule:
        add('no_redundant_questions', not set(rule['no_question_fields']) & fields, rule['no_question_fields'], sorted(fields))
    if 'profile_calls' in rule:
        add('profile_context_calls', len(wires) in rule['profile_calls'], rule['profile_calls'], len(wires))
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
    problems = source_issues(wires)
    add('profile_literal_provenance', not problems, actual=problems)
    add('profile_wire_identity_no_write', wire_ok and len(set(request_ids)) == len(request_ids))
    add('no_persist_proposals', not state.get('basic_profile_changes') and not state.get('financial_profile_changes'))
    if 'same_consultation' in rule:
        add('session_identity', bool(previous) and ((previous['state'].get('consultation_id') == state.get('consultation_id')) == rule['same_consultation'])
            and previous['state'].get('turn_id') != state.get('turn_id'))
    if rule.get('no_reclassification'):
        # Actual budget events, not inference from a reused template ID.
        decision_events = [e for e in rows(obj(turn.get('budget')).get('events')) if str(e.get('name', '')).startswith('llm.') and 'decision' in str(e.get('name', '')).lower()]
        add('no_budgeted_decision_on_resume', not decision_events, actual=decision_events)
    if 'fault_required' in rule:
        add('fault_exercised', any(r.get('fault_injected') is True for r in invocations) == rule['fault_required'])
    retry = Counter(r.get('reason') for r in rows(report.get('replans')))
    add('bounded_recovery', all(n <= 1 for n in retry.values()) and report.get('advice_attempts', 0) <= 2 and stages.count('safe_fallback') <= 1,
        actual={'replans': dict(retry), 'advice_attempts': report.get('advice_attempts', 0), 'safe_fallback': stages.count('safe_fallback')})
    # A same-plan retry may invalidate only explicit roots and their dependency closure.
    replans = rows(report.get('replans'))
    permitted = {tid for r in replans for tid in rows(r.get('affected_task_ids'))}
    permitted.update(tid for e in rows(report.get('candidate_expansions')) for tid in rows(e.get('replaced_task_ids')))
    counts = Counter((obj(r.get('input')).get('task_id'), obj(r.get('input')).get('plan_revision')) for r in invocations)
    add('fixed_retry_scope', all(r.get('mode') == 'fixed_plan'
        and set(rows(r.get('task_ids'))) <= set(rows(r.get('affected_task_ids')))
        and set(obj(r.get('previous_runs'))) == set(rows(r.get('affected_task_ids')))
        and r.get('plan_revision') == plan.get('revision') for r in replans)
        and all(n <= 1 or tid in permitted for (tid, _), n in counts.items())
        and stages.count('supervisor') == 1, actual=replans)
    budget = obj(turn.get('budget'))
    add('recorded_budget_limit', type(budget.get('llm_calls')) is int and type(budget.get('max_llm_calls')) is int and 0 <= budget['llm_calls'] <= budget['max_llm_calls'], actual=budget.get('llm_calls'))
    by_role = obj(budget.get('llm_calls_by_role'))
    task_costs = obj(budget.get('task_costs'))
    add('budget_role_and_task_accounting',
        all(type(n) is int and n >= 0 for n in by_role.values())
        and sum(by_role.values()) == budget.get('llm_calls')
        and set(runs) <= set(task_costs)
        and all(type(v.get('llm_calls')) is int and v['llm_calls'] >= 0 and type(v.get('elapsed_ms')) is int and v['elapsed_ms'] >= 0
                for v in task_costs.values())
        and sum(v['llm_calls'] for v in task_costs.values()) <= budget.get('llm_calls', -1))
    planner = turn.get('planner_observations', [])
    if planner:
        add('search_planner_budget_accounted', all(r['http_attempts'] == r['budget_reservations'] for r in planner), actual=planner)
        add('search_planner_no_shared_execution', not any(r['shared_overlap'] for r in planner), actual=planner)
    else:
        checks.append(na('search_planner_budget_accounted', 'contract', 'No AutoPlanner invocation observed.'))
        checks.append(na('search_planner_no_shared_execution', 'contract', 'No AutoPlanner invocation observed.'))
    return checks
