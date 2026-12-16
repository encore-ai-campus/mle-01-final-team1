"""Evaluate the production Supervisor factory, not the legacy Planner alone.
All profile/memory inputs are synthetic; no persistent writes are performed.
"""
from copy import deepcopy
from dataclasses import asdict, replace
import json

from ..common.metrics import check, exact, set_metrics, matches_any, na
from ..common.report import record
from ..common.judge import semantic_checks
from ..common.options import NeedsLive
from ..common.trace import current_trace
from ..common.metrics import usage_total
from ..common.diagnostics import error_details
from .mock_services import MockPreparation
from .context_mock import MockContext, call_counts, grade_wire, defer_mock_dependent
from .observations import applied_templates, decision_status, judge_view
from .scenario_gold_checks import grade, legacy_independent_checks


class OfflineDecider:
    model = 'offline_no_model'

    def __init__(self):
        self.calls = 0
        self.usage = []
        self.input_sizes = []

    def __call__(self, context):
        self.calls += 1
        raise NeedsLive('Actual Planner required; run Live')


def _fields(rows, scoped=False):
    return [(str(r.get('scope', '')) + ':' + r['field']) if scoped else r['field']
            for r in rows if isinstance(r, dict) and isinstance(r.get('field'), str)]


def _set_check(checks, metrics, name, group, actual, required, allowed=None, *, critical=False):
    sm = set_metrics(actual, required, allowed)
    checks.append(check(name, group, not sm['missing'] and not sm['unexpected'],
                        expected={'required': required, 'allowed': allowed}, actual=actual,
                        critical=critical, score=sm['f1']))
    metrics[name + '_f1'] = sm['f1']


def _semantic_checks(exp, route, selected, effective_template, result, patch, calls, checks, metrics):
    """Independent checks against the approved oracle, never used for routing."""
    if 'template_sets' in exp:
        actual = selected.get('template_ids') if selected else ([effective_template] if effective_template else [])
        alternatives = exp['template_sets']
        if not actual:
            checks.append(check('template_selection', 'decision', expected=alternatives, note='Effective template not observed; raw Decision is not an executed selection'))
        else:
            f1 = max((set_metrics(actual, gold)['f1'] for gold in alternatives), default=0.0)
            correct = any(set(actual) == set(gold) for gold in alternatives)
            checks.append(check('template_selection', 'decision', correct, expected=alternatives, actual=actual, score=f1))
            metrics.update(template_exact_match=float(correct), template_f1=f1)
    if 'decision_template_sets' in exp or 'decision_routes' in exp:
        if route is None:
            checks.append(check('decision_observed', 'decision', False, note='Decision response required but not observed')
                          if exp.get('decision_required') else na('decision_observed', 'decision', 'No Decision response on this route; inspect model/call diagnostics'))
        else:
            if 'decision_template_sets' in exp:
                actual = [s['template_id'] for s in route['selections']]
                gold = exp['decision_template_sets']
                ok = any(set(actual) == set(x) for x in gold)
                checks.append(check('decision_templates', 'decision', ok, expected=gold, actual=actual))
                metrics['decision_template_exact_match'] = float(ok)
            if 'decision_routes' in exp:
                ok = route['kind'] in exp['decision_routes']
                checks.append(check('decision_route', 'decision', ok, expected=exp['decision_routes'], actual=route['kind']))
                metrics['decision_route_accuracy'] = float(ok)
    if 'continuity_kind' in exp:
        actual = (route or {}).get('continuity') or {}
        checks.append(check('continuity', 'decision', actual.get('kind') == exp['continuity_kind'] if route else None,
                            expected=exp['continuity_kind'], actual=actual, note=None if route else 'Decision not observed'))
        metrics['continuity_accuracy'] = checks[-1]['score']
    if 'scenario_template_ids' in exp:
        from agent.supervisor.planning.scenarios.registry import is_strategy
        ids = [s['template_id'] for s in (route or {}).get('selections', []) if is_strategy(s['template_id'])]
        if not route and effective_template and is_strategy(effective_template):
            ids = [effective_template]
        _set_check(checks, metrics, 'scenario_type', 'decision', ids, exp['scenario_template_ids'])
    if 'scenario_necessity' in exp:
        # Compare an executed plan, not the selected strategy or a draft blueprint.
        if result['route'] == 'plan_validator':
            value = result['scenario_count'] > 1
            checks.append(exact('scenario_necessity', 'plan', value, exp['scenario_necessity'], critical=True))
            metrics['scenario_necessity_accuracy'] = float(value == exp['scenario_necessity'])
        else:
            checks.append(na('scenario_necessity', 'plan', 'No published plan at this turn'))
    if 'branch_count' in exp and result['route'] == 'plan_validator':
        checks.append(check('published_branch_count', 'plan', result['scenario_count'] in exp['branch_count'],
                            expected=exp['branch_count'], actual=result['scenario_count'], critical=True))
    if exp.get('no_guidance_only_execution') and result['route'] == 'plan_validator':
        from agent.supervisor.planning.scenarios.registry import draft_only
        ids = (selected or {}).get('template_ids') or ([effective_template] if effective_template else [])
        prohibited = any(draft_only(tid) for tid in ids) and result['scenario_count'] > 1
        checks.append(check('guidance_only_execution', 'plan', not prohibited, actual=ids, critical=True))
    request = (selected or {}).get('request')
    for key in ('required_information', 'optional_information', 'conditional_information'):
        if key not in exp:
            continue
        if request is None:
            checks.append(check(key, 'requirements', expected=exp[key], note='Composer contract not observed'))
        else:
            gold, allowed = exp[key], exp.get(key + '_allowed')
            scoped = any(isinstance(v, dict) for v in gold + (allowed or []))
            _set_check(checks, metrics, key, 'requirements', _fields(request.get(key, []), scoped),
                       _fields(gold, scoped) if scoped else gold,
                       _fields(allowed, scoped) if scoped and allowed is not None else allowed,
                       critical=key == 'required_information')
    if 'memory_policy' in exp:
        policy = (request or {}).get('memory', {}).get('policy')
        checks.append(check('memory_policy', 'context', policy == exp['memory_policy'] if policy is not None else None,
                            expected=exp['memory_policy'], actual=policy, note=None if policy is not None else 'No Composer request'))
        metrics['memory_policy_accuracy'] = checks[-1]['score']
    if 'allow_long_term_memory' in exp:
        value = (request or {}).get('memory', {}).get('allow_long_term')
        checks.append(check('allow_long_term_memory', 'context', value == exp['allow_long_term_memory'] if value is not None else None,
                            expected=exp['allow_long_term_memory'], actual=value, critical=True))
    pending = [q for q in patch.get('pending_input', []) if q.get('status') == 'pending']
    fields = sorted({f for q in pending for f in q.get('fields', []) if isinstance(f, str)})
    if 'required_question_fields' in exp:
        _set_check(checks, metrics, 'clarification_fields', 'requirements', fields, exp['required_question_fields'],
                   exp.get('allowed_question_fields'), critical=True)
    if 'forbidden_question_fields' in exp:
        checks.append(check('no_redundant_questions', 'requirements', not set(fields) & set(exp['forbidden_question_fields']),
                            expected=exp['forbidden_question_fields'], actual=fields, critical=True))
    for key, actual in calls.items():
        limit = exp.get('max_' + key)
        if limit is not None:
            checks.append(check('max_' + key, 'efficiency', actual <= limit if actual is not None else None,
                                expected=limit, actual=actual))
            metrics['unnecessary_' + key + '_case'] = float(actual > limit) if actual is not None else None


def run(case, opts):
    from agent.supervisor.testing.evaluator import profile_fixture, FixtureServices, initial_source, new_turn, evaluate
    from agent.supervisor.engine.runtime import as_jsonable
    from agent.supervisor.supervisor_main import Supervisor
    from agent.supervisor.services.llm.openai_api import OpenAIDecider
    from agent.supervisor.services.ports import SupervisorPorts
    from agent.graph.execution_policy import ExecutionBudget

    log = current_trace()
    inp = deepcopy(case['input'])
    exp = case['expected']
    if case['kind'] == 'native':
        native = deepcopy(inp['native_case'])
        turn = {'question': case['question'], **deepcopy(exp['native_turn'])}
        native['turns'] = [turn]
        profile = profile_fixture(native)
    else:
        profile = deepcopy(inp.get('profile', {'basic_profile': {}, 'financial_profile': {}}))
        for domain in ('basic_profile', 'financial_profile'):
            profile.setdefault(domain, {})
        required = exp.get('required_agents', [])
        allowed = exp.get('allowed_agents', ['product', 'policy', 'fund'])
        turn = {'question': case['question'], 'routes': exp.get('routes', ['plan_validator']),
                'required_agents': required, 'allowed_agents': allowed,
                'branch_count': exp.get('branch_count', list(range(exp.get('max_scenarios', 3) + 1))),
                'dependencies': exp.get('dependencies', []), 'task_chains': exp.get('task_chains', []),
                'requirements': exp.get('requirements', []), 'review': exp.get('review', '질문에 맞는 계획을 수립한다.'),
                'no_save': exp.get('no_save', True)}
    class Services(FixtureServices):
        def memory(self, request):
            self.memory_queries.append(deepcopy(request))
            found = []
            for item in inp.get('memory_fixtures', []):
                if matches_any(request.get('query', ''), item['query_patterns']):
                    m = item['memory']
                    if not request.get('memory_types') or m['memory_type'] in request['memory_types']:
                        found.append(deepcopy(m))
            found = found[:request.get('limit', 10)]
            return {'retrieval_status': 'found' if found else 'no_match', 'retrieved': found}
    services = Services(profile, with_profile_prepare=False)
    preparation = MockPreparation(inp)
    context_mock = MockContext(inp, profile)
    if inp.get('advice_snapshot'):
        services.snapshot = deepcopy(inp['advice_snapshot'])
    ports = SupervisorPorts(profile_agent=preparation, get_profile_fields=services.read, retrieve_memory=services.memory,
        load_memory_context=services.memory, load_advice_snapshot=services.advice, prepare_context=context_mock)
    port_calls = []
    def observed(name, fn):
        if fn is None:
            return None
        def invoke(request):
            port_calls.append({'port': name, 'request': deepcopy(request)})
            try:
                result = log.call('supervisor.' + name, fn, request, input_data=request,
                                  message='합성 사용자 서비스 경계', console=True)
                port_calls[-1]['response'] = deepcopy(result)
                return result
            except Exception as exc:
                port_calls[-1]['error'] = error_details(exc)
                raise
        return invoke
    ports = replace(ports, **{name: observed(name, getattr(ports, name)) for name in
                    ('profile_agent', 'get_profile_fields', 'retrieve_memory', 'load_memory_context', 'load_advice_snapshot', 'prepare_context')})
    base = initial_source(profile)
    base.update(deepcopy(inp.get('state', {})))
    source = new_turn(base, case['question'], True)
    # Match actual live CLI context intake; new_turn resets the transient context.
    from agent.consultation.context import collect_context
    from agent.consultation.scope import update_context
    source['consultation_context'] = collect_context({}, case['question'], source['turn_id'], first=True)
    source['consultation_context'] = update_context(source, case['question'])
    if inp.get('active_consultation'):
        from agent.supervisor.context.continuity.session import attach_active
        snapshot = deepcopy(inp['active_consultation'])
        snapshot.update(consultation_id=source['consultation_id'], version=1)
        source['consultation_context'] = attach_active(source['consultation_context'], snapshot, source)
    if inp.get('state_overlay'):
        source.update(deepcopy(inp['state_overlay']))
    original = as_jsonable(source)
    trace, decisions, selected, planner_contexts = [], [], [], []
    decision_attempts, semantic_failures, application_failures = [], [], []
    model = OpenAIDecider.from_env() if opts.mode == 'live' else OfflineDecider()
    budget = ExecutionBudget.from_env() if opts.mode == 'live' else None
    def decide(context):
        planner_contexts.append(deepcopy(context.get('semantic_selection') or context.get('template_guidance') or {}))
        return log.call('supervisor.planner', model, context, input_data=planner_contexts[-1],
                        message='실제 Planner 구조화 응답', console=True)
    def trace_sink(event):
        item = as_jsonable(event)
        trace.append(item)
        log.emit('supervisor.node', 'process', data=item, message=str(item.get('node', 'unknown')),
                 console=item.get('node') in {'semantic_selection', 'template_compile', 'context_join', 'plan', 'finalize'})
    kw = {'max_reason_calls': opts.max_reason_calls, 'trace_sink': trace_sink}
    if opts.mode == 'live':
        supervisor = Supervisor.from_env(planner=decide, ports=ports, budget=budget, **kw)
    else:
        supervisor = Supervisor(decide, ports, adaptive=True, semantic_enabled=False,
                                context_model=lambda **kwargs: None, **kw)
    # Capture the exact exception at the native fallback boundary, without
    # changing the controller or printing raw provider payloads.
    import sys
    original_note = supervisor._note
    def observe_note(code, *args, **kwargs):
        if code == 'SEMANTIC_SELECTION_FAILED':
            exc = sys.exc_info()[1]
            details = error_details(exc) if exc is not None else {'error_type': kwargs.get('error_type')}
            semantic_failures.append({'code': code, **details})
        elif code in {'SEMANTIC_RECIPE_REJECTED', 'SEMANTIC_INFO_PROMOTION_REJECTED', 'SCENARIO_NATIVE_PROMOTION_REJECTED', 'SEMANTIC_PROMOTION_REJECTED', 'SEMANTIC_BLUEPRINT_UNAVAILABLE', 'PREPARE_CONTEXT_REJECTED'}:
            exc = sys.exc_info()[1]
            application_failures.append({'code': code, **(error_details(exc) if exc is not None else {'error_type': kwargs.get('error_type')})})
        return original_note(code, *args, **kwargs)
    supervisor._note = observe_note
    selector = supervisor.semantic_selector
    if selector is not None:
        def select(turn, catalog, **kwargs):
            attempt = {'status': 'started'}
            decision_attempts.append(attempt)
            try:
                route = log.call('supervisor.decision', selector, turn, catalog, **kwargs,
                                 input_data={'question': turn.question, 'active_context': turn.active_context,
                                             'template_ids': list(catalog)}, result_view=asdict,
                                 message='실제 Decision 구조화 응답', console=True)
                decisions.append(asdict(route))
                attempt.update(status='returned', response_index=len(decisions) - 1)
                return route
            except Exception as exc:
                attempt.update(status='error', **error_details(exc))
                raise
        supervisor.semantic_selector = select
    # The production controller clears semantic_selection after run. Capture the
    # actual composed request before that cleanup, without re-composing an oracle.
    original_initial = supervisor.initial
    def initial(state):
        work = original_initial(state)
        s = supervisor.semantic_selection
        if s is not None:
            selected.append({'template_ids': [x.template_id for x in s.route.selections],
                              'request': deepcopy(s.request), 'scenario_template': s.scenario_template,
                              'route': asdict(s.route), 'guided_only': s.guided_only,
                              'scenario_options': [asdict(o) for o in s.scenario_options],
                              'resolved_information': deepcopy(list(s.prepared_context['resolved'].values())) if s.prepared_context is not None and isinstance(s.prepared_context.get('resolved'), dict) else deepcopy((s.resolved_guidance or {}).get('resolved_information')),
                              'missing_information': deepcopy((s.resolved_guidance or {}).get('missing_information'))})
            log.emit('supervisor.composer', 'process', data=selected[-1], message='실제 Composer 정보 요구 계약')
        return work
    supervisor.initial = initial
    try:
        outcome = log.call('supervisor.run', supervisor.run, source, use_graph=True, input_data=original,
                           message='운영 Supervisor 실행', console=True,
                           result_view=lambda o: {'next_node': o.next_node, 'state_patch': as_jsonable(o.update), 'tool_calls': o.tool_calls})
    except Exception as exc:
        if opts.mode == 'fixture' and model.calls:
            raise NeedsLive('Actual Planner required; Fixture not scored') from None
        partial = {'next_node': None, 'state_patch': None, 'trace': trace,
                   'decisions': decisions, 'decision_attempts': decision_attempts,
                   'semantic_failures': semantic_failures, 'application_failures': application_failures, 'composed_requests': selected,
                   'effective_template': supervisor.last_template_id, 'port_calls': port_calls,
                   'mock_context_limitations': list(dict.fromkeys(context_mock.unsupported)),
                   'execution_budget': budget.report() if budget else {}}
        from agent.supervisor.planning.scenarios.registry import strategy_ids
        partial_checks, partial_metrics = grade(exp, partial, strategy_ids=strategy_ids())
        partial_checks.extend(grade_wire(partial, source, check))
        defer_mock_dependent(partial_checks, partial_metrics, context_mock.unsupported, partial)
        rec = record(case, partial, partial_checks, metrics=partial_metrics,
                     observations={'decision_status': decision_status(partial), 'context_boundary': 'isolated_mock_ports', **call_counts(port_calls)})
        rec.update(status='execution_error', error_stage='supervisor_runtime', **error_details(exc))
        return rec
    if opts.mode == 'fixture' and model.calls:
        raise NeedsLive('Actual Planner required; Fixture not scored')
    patch = as_jsonable(outcome.update)
    plan = patch.get('execution_plan') or {}
    tasks = plan.get('tasks', [])
    execution = budget.report() if budget else {'llm_calls': 0, 'events': []}
    decision_calls = sum(e.get('name') == 'llm.decision' for e in execution['events'])
    planner_calls = model.calls
    calls = dict(decision_calls=decision_calls, planner_calls=planner_calls, **call_counts(port_calls),
                 advice_snapshot_calls=sum(c['port'] == 'load_advice_snapshot' for c in port_calls))
    actual = {'next_node': outcome.next_node, 'state_patch': patch, 'trace': trace, 'decisions': decisions,
              'composed_requests': selected, 'effective_template': supervisor.last_template_id,
              'template_gate': supervisor.template_gate, 'profile_reads': services.reads,
              'memory_requests': services.memory_queries, 'port_calls': port_calls, 'planner_contexts': planner_contexts,
               'execution_budget': execution, 'decision_attempts': decision_attempts,
               'semantic_failures': semantic_failures, 'application_failures': application_failures,
               'mock_preparation_limitations': list(dict.fromkeys(preparation.unsupported)),
               'mock_context_limitations': list(dict.fromkeys(context_mock.unsupported))}
    actual['applied_template_ids'] = applied_templates(selected, supervisor.last_template_id, patch, outcome.next_node, trace)
    try:
        result = evaluate(turn, source, original, outcome, profile, services.snapshot)
    except Exception as exc:
        rec = record(case, actual, [], observations={'decision_status': decision_status(actual), 'context_boundary': 'isolated_mock_ports'})
        rec.update(status='execution_error', error_stage='native_evaluation', **error_details(exc))
        return rec
    checks, metrics = [], {}
    for c in result['checks']:
        name = c['name']
        group = 'requirements' if name == 'clarification_contract' else 'context' if name in {'profile_read_only', 'approval_boundary', 'hypothetical_no_save'} else 'plan'
        checks.append(check(name, group, c['passed'], actual=c.get('detail'), critical=name in
                            {'route', 'required_agents', 'allowed_agents', 'dag_and_intent_contract', 'approval_boundary', 'profile_read_only', 'input_unchanged', 'candidate_budget', 'branch_count'}))
    if outcome.next_node == 'plan_validator':
        _set_check(checks, metrics, 'agent_selection', 'plan', result['agents'], turn.get('required_agents', []), turn.get('allowed_agents', []))
    if 'max_scenarios' in exp:
        checks.append(check('max_scenarios', 'plan', result['scenario_count'] <= exp['max_scenarios'], expected=exp['max_scenarios'], actual=result['scenario_count'], critical=True))
    metrics['plan_accuracy'] = float(result['structural_pass'])
    if any(k in exp for k in ('decision_oracle', 'plan_oracle', 'requirements_oracle')):
        from agent.supervisor.planning.scenarios.registry import strategy_ids
        checks = legacy_independent_checks(checks)
        legacy = {k: v for k, v in exp.items() if k.startswith('max_') or k in ('memory_policy', 'allow_long_term_memory', 'continuity_kind')}
        _semantic_checks(legacy, decisions[-1] if decisions else None, selected[-1] if selected else None,
                         supervisor.last_template_id, result, patch, calls, checks, metrics)
        oracle_checks, oracle_metrics = grade(exp, actual, strategy_ids=strategy_ids())
        checks.extend(oracle_checks)
        metrics.update(oracle_metrics)
    else:
        _semantic_checks(exp, decisions[-1] if decisions else None, selected[-1] if selected else None,
                          supervisor.last_template_id, result, patch, calls, checks, metrics)
    sem = deepcopy(exp.get('semantic_checks', []))
    for agent, patterns in exp.get('instruction_patterns', {}).items():
        body = json.dumps([t for t in tasks if t.get('agent') == agent], ensure_ascii=False)
        for i, alternatives in enumerate(patterns):
            checks.append(check(f'instruction:{agent}:{i}', 'plan', matches_any(body, alternatives), expected=alternatives, actual=body))
    for row in result.get('requirement_evidence', {}).get('items', []):
        if row['status'] != 'not_applicable':
            sem.append({'id': 'req_' + row['id'], 'group': 'plan', 'description': row['description']})
    # Old gold fields specify actual Profile request semantics, not the Composer read scope.
    for key in ('required_profile_fields', 'optional_profile_fields'):
        if key in exp:
            sem.append({'id': key, 'group': 'requirements', 'description': f'실제 요청과 추가 질문이 {key}={exp[key]}를 올바르게 구분하는지 평가. 부가 조회 범위를 필수 질문으로 해석하지 않는다.'})
    if 'memory_request_required' in exp:
        required = exp['memory_request_required']
        got = bool(calls['memory_calls'])
        checks.append(exact('memory_request_presence', 'context', got, required))
        metrics['memory_request_accuracy'] = float(got == required)
        if required and exp.get('memory_query_patterns'):
            from .context_mock import memory_requested
            queries = [str(r.get('query', '')) for r in services.memory_queries]
            for call in port_calls:
                if call['port'] == 'prepare_context' and memory_requested(call['request']):
                    queries.extend((m.get('reference') or ' / '.join(m.get('purpose', []))) for m in call['request'].get('memory_scopes', []) if m.get('allow_long_term') and m.get('policy') != 'none')
            ok = any(matches_any(q, exp['memory_query_patterns']) for q in queries)
            checks.append(check('memory_request_relevance', 'context', ok, expected=exp['memory_query_patterns'], actual=queries))
        if exp.get('expected_memory_usage'):
            sem.append({'id': 'memory_utilization', 'group': 'context', 'description': '; '.join(exp['expected_memory_usage'])})
    for item in sem:
        item['group'] = {'instruction': 'plan', 'profile': 'requirements', 'memory': 'context'}.get(item['group'], item['group'])
    checks.extend(grade_wire(actual, source, check))
    actual['judge_evidence_view'] = judge_view(actual, calls)
    # Do not spend a judge call on a plan blocked by an unspecified fixture.
    blocked_fixture = bool(context_mock.unsupported and actual.get('next_node') != 'plan_validator')
    sem_checks, judge = semantic_checks(case, actual['judge_evidence_view'], sem, enabled=opts.judge and opts.mode == 'live' and not blocked_fixture, model=opts.judge_model)
    checks.extend(sem_checks)
    defer_mock_dependent(checks, metrics, context_mock.unsupported, actual)
    decision_usage = getattr(selector, 'usage', []) if selector is not None else []
    dt = usage_total(decision_usage, decision_calls)
    pt = usage_total(model.usage, planner_calls)
    all_calls = execution['llm_calls']
    tokens = dt + pt if dt is not None and pt is not None and all_calls == decision_calls + planner_calls else None
    obs = {**calls, 'llm_calls': all_calls, 'total_tokens': tokens, 'decision_tokens': dt, 'planner_tokens': pt,
           'decision_model': getattr(selector, 'model', None), 'planner_model': model.model,
           'decision_usage': decision_usage, 'planner_usage': model.usage, 'model_calls_scope': 'request_budget',
           'profile_memory_integration_measured': False,
           'context_boundary': 'isolated_integrated_mock' if calls['context_prepare_calls'] else 'isolated_mock_ports_no_integrated_call',
           'prepare_context_request_observed': bool(calls['context_prepare_calls']),
           'decision_status': decision_status(actual), **judge}
    review = None
    if opts.mode == 'live' and selector is None and exp.get('decision_required'):
        review = 'Decision Model disabled/unavailable; no actual decision score'
    if exp.get('require_integrated_context') and not calls['context_prepare_calls']:
        review = 'Expected integrated context request was not observed'
    if context_mock.unsupported:
        review = (review + '; ' if review else '') + 'Independent Profile fixture incomplete; request scored, dependent results reviewed'
    if preparation.unsupported:
        review = (review + '; ' if review else '') + 'Profile preparation not independently specified in input fixture; snapshot-only mock'
    rec = record(case, actual, checks, metrics=metrics, observations=obs, review=review)
    if preparation.unsupported or context_mock.unsupported:
        rec['eligible_for_aggregation'] = False
    return rec
