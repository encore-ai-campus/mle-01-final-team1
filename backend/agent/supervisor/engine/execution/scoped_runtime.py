"""Server-owned scoped job publication and dispatch. No LLM, no financial arithmetic."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json

from agent.supervisor.planning.scoped_execution import (
    SUPPORTED, STRATEGIES, compile_jobs, registered_fields, normalize,
)

KEY = 'supervisor_scoped_execution_v1'
MARKER = '[supervisor_scoped_v1:'
PREFIX = 'sv5_'
TOOLS = frozenset({'calculate_savings_principal', 'calculate_deposit_maturity',
                   'calculate_savings_maturity', 'calculate_early_termination',
                   'calculate_early_repayment', 'solve_loan_capacity', 'project_future_assets',
                   'calculate_goal_amount', 'calculate_scoped_housing_cost',
                   'calculate_scoped_reallocation', 'calculate_scoped_goal_debt',
                   'calculate_scoped_goal_funding'})


def digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=True, allow_nan=False,
                                    separators=(',', ':')).encode()).hexdigest()


def _identity(source):
    ids = {k: source.get(k) for k in ('consultation_id', 'turn_id')}
    if not all(isinstance(v, str) and v for v in ids.values()):
        raise ValueError('SCOPED_IDENTITY_REQUIRED')
    return ids


def _fact(tid, key, row):
    if (not isinstance(row, dict) or row.get('source') != 'user_reported'
            or not isinstance(row.get('quote'), str) or not row['quote'].strip()
            or not isinstance(row.get('source_turn_id'), str) or not row['source_turn_id']):
        raise ValueError('SCOPED_PROVENANCE_REQUIRED:' + key)
    field = dict(registered_fields(tid))[key]
    return {'value': normalize(field, row['value']), 'quote': row['quote'],
            'source': 'user_reported', 'source_turn_id': row['source_turn_id']}


def make_tasks(tid, question, source):
    """No prepared input can enter the manifest without a validated session fact."""
    if tid not in SUPPORTED:
        raise ValueError('SCOPED_UNKNOWN_TEMPLATE')
    context = source.get('consultation_context') or {}
    raw = context.get('facts') or {}
    facts = {key: _fact(tid, key, raw[key]) for key, _ in registered_fields(tid) if key in raw}
    jobs, values, missing = compile_jobs(tid, question, facts)
    if missing:
        return [], None, missing
    identity = _identity(source)
    tasks, entries = [], {}
    for job in jobs:
        body = {**identity, 'template_id': tid, 'leaf': job.leaf, 'branch': job.branch,
                'tool': job.tool, 'fields': dict(job.fields), 'constants': dict(job.constants),
                'facts': {key: deepcopy(facts[key]) for key in dict(job.fields).values()}}
        if job.tool in {'calculate_savings_maturity', 'calculate_deposit_maturity'}:
            from agent.supervisor.planning.scoped_execution import source_key
            for name in ('interest_method', 'maturity_interest_method', 'maturity_kind'):
                key = source_key(tid, name)
                if key in facts:
                    body['facts'][key] = deepcopy(facts[key])
        if job.tool not in TOOLS:
            raise ValueError('SCOPED_TOOL_NOT_ALLOWED')
        sig = digest(body)
        task_id = PREFIX + sig[:24]
        tasks.append({'task_id': task_id, 'agent': 'fund', 'scenario_id': job.branch,
                      'depends_on': [], 'objective': MARKER + sig + '] ' + job.title})
        entries[task_id] = body
    scenario = None
    if tid in STRATEGIES:
        from agent.supervisor.planning.scenarios.registry import scenario_recipe
        horizon = (max(values['a_term_months'], values['b_term_months'])
                   if tid == 'savings_plan_comparison' else values['horizon_months'])
        scenario = {'scenarios': [{'id': b.id, 'label': b.label, 'overrides': {},
                    'assumptions': {'horizon_months': horizon, 'notes': b.notes}}
                    for b in scenario_recipe(tid).branches]}
        if {t['scenario_id'] for t in tasks} != {b['id'] for b in scenario['scenarios']}:
            raise ValueError('SCOPED_BRANCH_MISMATCH')
    return tasks, {'version': 1, **identity, 'template_id': tid, 'question': question,
                   'entries': entries, 'scenario_state': scenario}, []


def reserved(task):
    return str(task.get('task_id', '')).startswith(PREFIX) or str(task.get('objective', '')).startswith(MARKER)


def _verified_entry(state, task):
    context = state.get('consultation_context') or {}
    manifest = context.get(KEY) or {}
    if manifest.get('version') != 1 or manifest.get('consultation_id') != state.get('consultation_id'):
        raise ValueError('SCOPED_MANIFEST_IDENTITY')
    # A same-consultation retry of a server-authored plan can use the original
    # manifest only if all registered inputs still match exactly. A new plan
    # must publish a new manifest; stale jobs cannot consume revised values.
    body = (manifest.get('entries') or {}).get(task.get('task_id'))
    if not isinstance(body, dict) or body.get('consultation_id') != manifest['consultation_id'] or body.get('turn_id') != manifest.get('turn_id'):
        raise ValueError('SCOPED_MANIFEST_TASK')
    sig = digest(body)
    if (task.get('task_id') != PREFIX + sig[:24] or not str(task.get('objective', '')).startswith(MARKER + sig + '] ')
            or task.get('agent') != 'fund' or task.get('scenario_id') != body['branch']
            or task.get('depends_on') != [] or body['tool'] not in TOOLS):
        raise ValueError('SCOPED_TASK_CONTRACT')
    raw = context.get('facts') or {}
    for key, value in body['facts'].items():
        if _fact(body['template_id'], key, raw.get(key)) != value:
            raise ValueError('SCOPED_STALE_FACT')
    # Recompile using current authoritative facts, original selection and
    # original mode; reject any tampered tool name, mapping or constants.
    expected, recomputed, missing = make_tasks(body['template_id'], manifest['question'],
        {**state, 'turn_id': manifest['turn_id']})
    if missing or recomputed['entries'].get(task['task_id']) != body or not any(
            t['task_id'] == task['task_id'] and t['objective'] == task['objective'] for t in expected):
        raise ValueError('SCOPED_JOB_RECOMPILE_MISMATCH')
    return body


def project_input(state, task, payload, *, canonical=None):
    """Called at the actual parent Dispatcher boundary, after normal preparation."""
    if not reserved(task):
        return payload
    if canonical is None:
        from agent.consultation.context import canonical
    body = _verified_entry(state, task)
    facts, refs = {}, {}
    for arg, field in body['fields'].items():
        # Fund's existing declared semantic alias for deposit principal.
        key = 'deposit_principal_krw' if body['tool'] == 'calculate_deposit_maturity' and arg == 'principal_krw' else canonical(arg)
        if key in facts and facts[key] != body['facts'][field]:
            raise ValueError('SCOPED_ALIAS_COLLISION')
        facts[key] = deepcopy(body['facts'][field])
        refs[arg] = key
    # Only the validated job's values reach this Fund task; not the global
    # financial profile, the other strategy's numbers, or the original query.
    result = dict(payload)
    result['profile_view'] = {'basic_profile': {}, 'financial_profile': {}}
    result['user_query'] = task['objective']
    result['source_quotes'] = list(dict.fromkeys(row['quote'] for row in facts.values()))
    result['consultation_inputs'] = {**facts, KEY: {'body': deepcopy(body), 'refs': refs}}
    for field in ('extra_answers', 'prior_advice', 'revision_feedback'):
        result.pop(field, None)
    return result


def fund_calls(request):
    """Actual Fund runner invokes its existing schema/provenance engine.

    Constants come only from compiled jobs; numeric values use verified refs.
    A reserved marker without the matching job fails instead of invoking a model.
    """
    marker = (request.get('consultation_inputs') or {}).get(KEY)
    if not reserved(request):
        if marker is not None:
            raise ValueError('SCOPED_UNEXPECTED_MANIFEST')
        return None
    if not isinstance(marker, dict) or set(marker) != {'body', 'refs'}:
        raise ValueError('SCOPED_MISSING_MANIFEST')
    body, refs = marker['body'], marker['refs']
    sig = digest(body)
    if (request.get('task_id') != PREFIX + sig[:24] or not request['objective'].startswith(MARKER + sig + '] ')
            or request.get('scenario_id') != body['branch'] or body['tool'] not in TOOLS
            or set(refs) != set(body['fields']) or set(refs) & set(body['constants'])):
        raise ValueError('SCOPED_FUND_CONTRACT')
    # This digest is an integrity check, not authentication. Only the trusted
    # Dispatcher can inject these fields into AgentInput on the production path.
    for arg, key in refs.items():
        if request['consultation_inputs'].get(key) != body['facts'][body['fields'][arg]]:
            raise ValueError('SCOPED_FUND_FACT_MISMATCH')
    args = {arg: {'ref': f'consultation.{key}.value'} for arg, key in refs.items()}
    args.update(deepcopy(body['constants']))
    return [{'name': body['tool'], 'alias': 'scoped_result', 'arguments': args}]


def has_scoped_plan(state, plan):
    return any(reserved(t) for t in plan.get('tasks', []))


def advice_bindings(state, plan):
    """Preserve the existing Final Advice's template-instance handoff contract."""
    tasks = plan.get('tasks', [])
    if not has_scoped_plan(state, plan):
        return None
    bindings = []
    from agent.supervisor.planning.tasks.registry import REGISTRY
    for task in tasks:
        if reserved(task):
            body = _verified_entry(state, task)
            leaf = body['leaf']
        else:
            # Explicit branch-selected supplemental lookups. They are not
            # dependencies of the fixed calculation and never change it.
            from agent.supervisor.engine.execution.scenario_options import PREFIX as OPTION_PREFIX
            stem = OPTION_PREFIX + str(task.get('scenario_id')) + '_'
            if not task['task_id'].startswith(stem):
                return None
            suffix = task['task_id'][len(stem):]
            candidates = [t for t in REGISTRY if suffix.startswith(t + '_') or suffix == t]
            if not candidates:
                return None
            leaf = max(candidates, key=len)
        if leaf not in REGISTRY:
            raise ValueError('SCOPED_ADVICE_TEMPLATE')
        bindings.append({'scenario_id': task.get('scenario_id'), 'template_id': leaf,
                         'template_instance_id': task['task_id'], 'task_ids': [task['task_id']]})
    return {**_identity(state), 'plan_revision': plan['revision'], 'bindings': bindings}


def compile_selection_scoped(selection, source, question, validator):
    """Compile only explicitly selected new scalar jobs, then native validation."""
    from agent.supervisor.engine.execution.locked_runtime import _intent, fail, facts_for, validated_rows
    from agent.supervisor.engine.nodes.template_gate import _validated_plan
    from agent.supervisor.engine.contracts import validate_decision, validate_questions
    from agent.supervisor.planning.tasks.commands import validate
    main = [c for c in selection.route.selections if not c.scenario_branch and c.template_id != 'general']
    if len(main) != 1 or main[0].template_id not in SUPPORTED:
        fail('SCOPED_MIXED_TEMPLATE_UNSUPPORTED')
    tid = main[0].template_id
    if any(e['agent'] == 'fund' for e in selection.route.excluded_agents):
        fail('SCOPED_FUND_EXCLUDED')
    # A stale session fact is not authorization if the current Profile says
    # unavailable. Check all projected rows against this selection's scope.
    rows = validated_rows(selection, source, validator)
    available = facts_for(main[0], selection.request, rows, selection)
    context = deepcopy(source.get('consultation_context') or {})
    raw = context.setdefault('facts', {})
    allowed = dict(registered_fields(tid))
    for key in allowed:
        if key not in available:
            raw.pop(key, None)
            continue
        if key not in raw or normalize(allowed[key], raw[key]['value']) != normalize(allowed[key], available[key]['value']):
            # Resolved structured form input may precede Profile projection.
            matched = [q for q in source.get('pending_input', []) if q.get('status') == 'resolved'
                       and q.get('scenario_id') is None and q.get('target') in {'profile','supervisor'}
                       and key in (q.get('answers') or {}) and q['answers'][key] == available[key]['value']]
            if len(matched) != 1:
                fail('SCOPED_VERIFIED_FACT_NOT_PROJECTED')
            raw[key] = {'value': available[key]['value'], 'source': 'user_reported',
                        'quote': 'structured_answer:' + matched[0]['id'], 'source_turn_id': source['turn_id']}
    tasks, manifest, missing = make_tasks(tid, main[0].quote, {**source, 'consultation_context': context})
    selection.scoped_context = context
    if missing:
        # Conditional required inputs can be requested only if predeclared in
        # the registry; a declined/invalid field cannot be guessed or re-asked.
        ctx = selection.prepared_context or {}
        statuses = ctx.get('missing') or {}
        if any(statuses.get((main[0].scope, k)) in {'declined', 'failed', 'access_denied', 'conflict', 'invalid', 'unavailable'} for k in missing):
            fail('SCOPED_CONTEXT_NOT_AVAILABLE')
        questions = validate_questions([{'question': allowed[k].label + '을(를) 알려주세요.',
                                         'fields': [k], 'target': 'supervisor'} for k in missing])
        selection.resolved_guidance = {**(selection.resolved_guidance or {}), 'pending_questions': questions}
        decision = {'kind': 'ask_user', 'reason': '확정된 범위별 계산에 필요한 정보 확인',
                    'intent': _intent(question, source), 'pending_input': questions}
        validate_decision(decision)
        return decision, {'paths': [{'template_id': tid, 'path': 'held'}], 'waves': []}
    context[KEY] = manifest
    scenario = manifest['scenario_state']
    waves = validate(tasks, (scenario or {}).get('scenarios', []))
    decision = {'kind': 'submit_plan', 'reason': '검증된 범위별 독립 계산 DAG',
                'intent': _intent(question, source, mode='strategy_compare' if scenario else 'candidate_compare'),
                'execution_plan': {'tasks': tasks}}
    if scenario:
        decision['scenario_state'] = scenario
    return _validated_plan(decision), {'paths': [{'template_id': tid, 'path': 'base', 'task_ids': [t['task_id'] for t in tasks]}], 'waves': waves}


def verify_fund_output(state, task, output):
    """Acceptance additionally binds replayable inputs to the published job."""
    if not reserved(task):
        return []
    try:
        from decimal import Decimal, InvalidOperation
        body = _verified_entry(state, task)
        data = output['data']
        records = data['calculations']
        if len(records) != 1 or records[0]['tool'] != body['tool'] or records[0]['alias'] != 'scoped_result':
            raise ValueError('SCOPED_RESULT_TOOL')
        args = data['calculation_evidence'][records[0]['evidence_ref']]['inputs']
        expected = {arg: body['facts'][field]['value'] for arg, field in body['fields'].items()}
        expected.update(body['constants'])
        for key, value in expected.items():
            if key not in args:
                raise ValueError('SCOPED_RESULT_FIELD')
            actual = args[key]
            if type(value) in (int, float) and type(actual) in (int, float, str):
                try:
                    if Decimal(str(actual)) != Decimal(str(value)):
                        raise ValueError('SCOPED_RESULT_VALUE')
                except InvalidOperation as exc:
                    raise ValueError('SCOPED_RESULT_VALUE') from exc
            elif type(actual) is not type(value) or actual != value:
                raise ValueError('SCOPED_RESULT_VALUE')
        return []
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return ['SCOPED_CALCULATION_INPUT_MISMATCH']
