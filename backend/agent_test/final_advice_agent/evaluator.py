"""Evaluate individual template bindings, candidate authority and synthesis.
Fixture mode measures server contracts; Live measures actual composition as well.
"""
from copy import deepcopy

from ..common.metrics import check, exact, at, na, usage_total, same
from ..common.report import record
from .judge_scope import prose_observation, semantic_checks
from ..common.trace import current_trace
from .contract_audit import audit_final_advice
from .isolation import api_phase, isolated_case
from .quality_audit import add_quality_criteria, quality_report
from .roadmap_metric_sources import fund_metric_source_rows
from .evaluation_contract import JUDGE_GUIDANCE
from .delivery_audit import delivery_metrics, has_user_answer, presence_check
from .composition_evaluation import (additional_composition_checks, audit_fixed_advisory, case_semantic_delivery, judge_case as scoped_judge_case,
                                     judge_criteria, presentation_metrics, safety_result, split_judge_rows,
                                     visible_candidate_positions)


def _make_state(inp, question):
    from agent.node_agents.final_advice_agent.testing.fixtures import case, product, fund
    state = deepcopy(inp['state']) if 'state' in inp else case(inp['fixture'])
    state['messages'] = [*deepcopy(inp.get('history', [])), {'role': 'user', 'content': question}]
    if state.get('execution_plan'):
        state.setdefault('consultation_id', 'synthetic_advice_eval')
    # Data variations use existing production fixtures, not generated expectations.
    for tid, options in inp.get('product_variants', {}).items():
        t = next(t for t in state['execution_plan']['tasks'] if t['task_id'] == tid)
        state['agent_results'][tid] = product(t, **options)
    for tid, options in inp.get('fund_variants', {}).items():
        t = next(t for t in state['execution_plan']['tasks'] if t['task_id'] == tid)
        state['agent_results'][tid] = fund(t, **options)
    for tid in inp.get('drop_acceptance', []):
        state['review_results'].pop(tid, None)
    for edit in inp.get('edits', []):
        parent = state
        path = edit['path']
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = deepcopy(edit['value'])
    state.update(deepcopy(inp.get('state_overlay', {})))
    return state


def _candidate_key(ref):
    return (ref.get('source_task_id'), ref.get('source_run_id'), ref.get('candidate_id'))


def _candidate_checks(state, final, exp, checks, metrics):
    """Compare output to independently specified candidate/task identities.

    The original candidate list is not a global ranking. Canonical restored
    roster (when present) takes precedence over the model's prose order.
    Metadata-only refs do not count as visible delivery.
    """
    known = {}
    for tid, output in (state.get('agent_results') or {}).items():
        if 'accepted_task_ids' in exp and tid not in exp['accepted_task_ids']:
            continue
        for c in (output.get('data') or {}).get('candidates', []):
            known[tid, output.get('run_id'), c.get('candidate_id')] = c.get('name', '')
    sections = final.get('sections', [])
    returned = []
    visible, roster, ambiguous = {}, {}, set()
    for section in sections:
        text = str(section.get('title', '')) + '\n' + str(section.get('body', ''))
        refs = [_candidate_key(r) for r in section.get('candidate_refs', []) if isinstance(r, dict)]
        returned.extend(refs)
        # Order by actual rendered name position, rather than metadata order.
        positions, unresolved = visible_candidate_positions(text, refs, known)
        ambiguous.update(unresolved)
        for _, key in sorted(positions, key=lambda item: item[0]):
            tid, _, cid = key
            items = visible.setdefault(tid, [])
            if cid not in items:
                items.append(cid)
            if str(section.get('title', '')).startswith(('조회 후보 목록', '검증 후보 목록')):
                entries = roster.setdefault(tid, [])
                if cid not in entries:
                    entries.append(cid)
    checks.append(check('known_candidate_references', 'grounding', set(returned) <= set(known),
                        expected=[list(k) for k in known], actual=[list(k) for k in returned], critical=True))
    forbidden = set(exp.get('forbidden_candidate_ids', []))
    if forbidden:
        checks.append(check('excluded_candidates', 'candidate', not any(k[2] in forbidden for k in returned),
                            expected=sorted(forbidden), actual=[k[2] for k in returned], critical=True))
    if 'candidate_groups' in exp:
        hits = total = ordered = 0
        for group in exp['candidate_groups']:
            tid, gold = group['task_id'], group['candidate_ids']
            actual = roster.get(tid, visible.get(tid, []))
            total += len(gold)
            hits += len(set(gold) & set(actual))
            uncertain = any(k[0] == tid and k[2] in gold for k in ambiguous) and actual != gold
            if uncertain:
                checks.append(check('candidate_order:' + tid, 'candidate', expected=gold, actual=actual,
                                    note='Identical visible candidate names are ambiguous; review required', critical=True))
            else:
                ordered += actual == gold
                checks.append(exact('candidate_order:' + tid, 'candidate', actual, gold, critical=True))
        pending = any(c['name'].startswith('candidate_order:') and c['status'] == 'review' for c in checks)
        metrics['candidate_preservation_rate'] = hits / total if total and not pending else None
        metrics['native_order_consistency'] = ordered / len(exp['candidate_groups']) if exp['candidate_groups'] and not pending else None
    if 'roster_required' in exp:
        checks.append(exact('canonical_roster', 'candidate', bool(roster), exp['roster_required'], critical=True))
    return {'returned': [list(k) for k in returned], 'visible_by_task': visible, 'canonical_roster': roster,
            'ambiguous_visible_identity': [list(k) for k in sorted(ambiguous, key=str)]}


def _metric_checks(state, final, exp, checks, metrics):
    returned = [m for s in final.get('sections', []) for m in s.get('metrics', []) if isinstance(m, dict)]
    rules = exp.get('metric_values', [])
    passed = found = 0
    # Check each expected metric separately: one matching metric cannot hide
    # another missing metric. Scope disambiguates the same name across branches.
    for idx, rule in enumerate(rules):
        identity = [k for k in ('name', 'candidate_id', 'scenario_id', 'source_task_id', 'source_run_id', 'goal_ref', 'source_path') if k in rule]
        matches = [m for m in returned if all(k in m and same(m[k], rule[k]) for k in identity)]
        present = bool(matches)
        found += present
        correct = present and all(all(k in m and same(m[k], v) for k, v in rule.items()) for m in matches)
        passed += correct
        checks.append(check(f'metric:{idx}:{rule["name"]}', 'grounding', correct, expected=rule,
                            actual=matches, critical=True))
    if rules:
        metrics.update(metric_coverage=found / len(rules), numerical_accuracy=passed / len(rules))
    # For Fund metrics, independently check every emitted identity/value against
    # the supplied envelope, even when that metric was not a required gold fact.
    source = {}
    for tid, out in (state.get('agent_results') or {}).items():
        for m in fund_metric_source_rows(out):
            key = (tid, out.get('run_id'), m.get('scenario_id'), m.get('name'), m.get('evidence_ref'),
                   m.get('goal_ref'), m.get('source_path'))
            source.setdefault(key, []).append(m)
    fund_tasks = {t['task_id'] for t in (state.get('execution_plan') or {}).get('tasks', []) if t.get('agent') == 'fund'}
    for m in returned:
        key = (m.get('source_task_id'), m.get('source_run_id'), m.get('scenario_id'), m.get('name'), m.get('evidence_ref'),
               m.get('goal_ref'), m.get('source_path'))
        if key in source or m.get('source_task_id') in fund_tasks:
            ok = any(all(same(m.get(k), orig.get(k)) for k in ('value', 'unit', 'value_kind', 'amount_basis', 'as_of')) for orig in source.get(key, []))
            checks.append(check('source_metric:' + str(m.get('name')), 'grounding', ok, actual=m, critical=True))
    return returned


def _hierarchy_checks(diag, exp, context, checks, metrics):
    hierarchy = diag.get('advice_hierarchy') or {}
    branches = hierarchy.get('branches', [])
    if 'branches' in exp:
        by_stage = {b['stage_id']: b for b in branches}
        checks.append(exact('stage_ids', 'individual', sorted(by_stage), sorted(b['stage_id'] for b in exp['branches']), critical=True))
        for b in exp['branches']:
            actual = by_stage.get(b['stage_id'], {})
            for key, value in b.items():
                if key != 'stage_id':
                    checks.append(exact('branch:' + b['stage_id'] + ':' + key, 'individual', actual.get(key), value, critical=True))
    if 'template_bindings' in exp:
        # Actual model input provides the real task-level template mapping.
        observed = (context or {}).get('advice_hierarchy', {}).get('branches')
        if observed is None:
            checks.append(check('template_bindings', 'individual', expected=exp['template_bindings'], note='No model context observed'))
        else:
            actual = sorted((b['stage_id'], e.get('template_id') or '', tuple(e.get('task_ids', [])))
                            for b in observed for e in b.get('evaluations', []))
            expected = sorted((b['stage_id'], b['template_id'], tuple(b['task_ids'])) for b in exp['template_bindings'])
            checks.append(exact('template_bindings', 'individual', actual, expected, critical=True))
            metrics['binding_accuracy'] = checks[-1]['score']
    synthesis = hierarchy.get('synthesis') or {}
    if synthesis:
        checks.append(exact('ranking_authority', 'candidate', synthesis.get('ranking_authorized'), False, critical=True))
    if 'synthesis' in exp:
        for key, value in exp['synthesis'].items():
            checks.append(exact('synthesis:' + key, 'synthesis', synthesis.get(key), value, critical=True))
    if 'metric_leaders' in exp:
        expected = {r['metric']: sorted(r['leading_scenario_ids']) for r in exp['metric_leaders']}
        raw = synthesis.get('metric_assessments')
        if raw is None:
            checks.append(check('metric_leaders', 'synthesis', expected=expected, note='No metric assessments observed'))
        else:
            actual = {r['metric']: sorted(r['leading_scenario_ids']) for r in raw}
            checks.append(exact('metric_leaders', 'synthesis', actual, expected, critical=True))
            metrics['metric_leader_accuracy'] = checks[-1]['score']
    if synthesis.get('coverage') == 'partial':
        checks.append(check('partial_no_leader', 'synthesis', not synthesis.get('metric_assessments'), critical=True))
    # Empty or rejected layout is not treated as valid synthesis.
    if synthesis.get('mode') == 'scenario_then_synthesis' and 'native_contract' not in exp.get('synthesis', {}):
        checks.append(check('native_synthesis_contract', 'synthesis',
                            True if synthesis.get('native_contract') == 'validated' else None,
                            actual=synthesis.get('native_contract'), note='Native identity validation required'))
    return hierarchy


def _additional_gold_checks(final, diag, context, exp, checks, metrics, *, check_omission_codes=True):
    """Independently check structured comparison, omitted refs and exact sources.

    Do not treat a matching display name as provenance, nor a metadata-only
    comparison as an automatically valid strategy ranking.
    """
    def subset(item, rule):
        return isinstance(item, dict) and all(
            key in item and same(item[key], value)
            for key, value in rule.items())

    sections = final.get('sections') or []
    sections = [s for s in sections if isinstance(s, dict)]
    comparisons = [s['comparison'] for s in sections if isinstance(s.get('comparison'), dict)]
    rows = []
    differences = []
    for comparison in comparisons:
        for group in comparison.get('groups', []):
            for row in group.get('rows', []):
                rows.append({**row, 'agent': group.get('agent'), 'category': group.get('category'),
                             'scenario_id': group.get('scenario_id')})
        for row in comparison.get('rows', []):
            rows.append(row)
            differences.extend({**d, 'name': row.get('name')} for d in row.get('differences', []))
    facts = [r for s in sections for r in s.get('fact_refs', []) if isinstance(r, dict)]
    for key, observed, group in (
        ('comparison_rows', rows, 'synthesis'),
        ('scenario_differences', differences, 'synthesis'),
        ('required_fact_refs', facts, 'grounding'),
    ):
        for idx, rule in enumerate(exp.get(key, [])):
            checks.append(check(f'{key}:{idx}', group, any(subset(r, rule) for r in observed),
                                expected=rule, actual=observed, critical=True))
    if check_omission_codes and 'required_omission_codes' in exp:
        codes = sorted({r.get('code') for r in diag.get('omissions', [])
                        if isinstance(r, dict) and isinstance(r.get('code'), str)})
        checks.append(check('required_omission_codes', 'grounding',
                            set(exp['required_omission_codes']) <= set(codes),
                            expected=exp['required_omission_codes'], actual=codes, critical=True))
    # Fund metrics carry source_task_id in both the model context and output;
    # candidate metrics have a different, candidate_key-based context contract.
    # The current gold rules use only fields present in both Fund projections.
    if 'forbidden_metrics' in exp:
        visible = [r for s in sections for r in s.get('metrics', []) if isinstance(r, dict)]
        model_refs = [r for r in (context or {}).get('references', [])
                      if isinstance(r, dict) and r.get('kind') == 'M']
        for idx, rule in enumerate(exp['forbidden_metrics']):
            bad = [r for r in visible + model_refs if subset(r, rule)]
            checks.append(check(f'forbidden_metric:{idx}', 'grounding', not bad,
                                expected=rule, actual=bad, critical=True))


@isolated_case
def run(case, opts):
    from agent.node_agents.final_advice_agent.agent import run_final_advice
    from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
    from agent.node_agents.final_advice_agent.llm.openai_api import OpenAIAdviceModel
    from agent.graph.execution_policy import ExecutionBudget, budget_scope
    log = current_trace()
    inp, exp = case['input'], case['expected']
    state = _make_state(inp, case['question'])
    input_snapshot = deepcopy(state)
    replay = opts.mode == 'fixture'
    drafts = []
    class ObservedModel:
        def __init__(self):
            self.model = ReplayModel(draft=deepcopy(inp.get('replay_draft'))) if replay else None
            self.context = None
            self.calls = 0
        def invoke(self, context, config=None):
            self.context = deepcopy(context)
            # Count attempted invocations even if model initialization fails.
            self.calls += 1
            if self.model is None:
                self.model = OpenAIAdviceModel.from_env()
            with api_phase('advice_model', enabled=not replay):
                return log.call('advice.model', self.model.invoke, context, config=config,
                                input_data=context, message='Final Advice 모델 입력 및 반환', console=True)
    model = ObservedModel()
    def draft_sink(draft):
        drafts.append(deepcopy(draft))
        log.emit('advice.draft', 'process', data=draft, message='검증 통과 초안')
    # Advice-only budget: no dependency on the full consultation reserves.
    budget = ExecutionBudget(seconds=opts.timeout, max_calls=1) if not replay else None
    with budget_scope(budget):
        out = log.call('advice.compose', run_final_advice, state, model=model, general=inp.get('general', False),
                       draft_sink=draft_sink, reflection_advisory=deepcopy(inp.get('reflection_advisory')),
                       input_data={'state': state, 'general': inp.get('general', False)},
                       message='실제 Final Advice 실행', console=True)
    final, diag = out.get('final_advice') or {}, out.get('diagnostics') or {}
    has_answer = has_user_answer(final)
    log.emit('advice.diagnostics', 'process', data=diag, message='계층 평가 및 근거 상태', source='returned_record')
    statuses = exp.get('statuses', ['draft_ready', 'partial'])
    checks = [check('advice_status', 'grounding', out.get('status') in statuses, expected=statuses,
                    actual=out.get('status'), critical=True)]
    checks.append(presence_check(exp, out))
    metrics = {}
    checks.append(check('advice.single_model_invocation', 'quality', model.calls <= 1,
                        expected='at most one', actual=model.calls, critical=True))
    checks.append(exact('advice.model_attempt_accounting', 'quality', diag.get('model_calls'), model.calls, critical=True))
    checks.append(check('advice.input_unchanged', 'grounding', state == input_snapshot, critical=True))
    if 'accepted_task_ids' in exp:
        checks.append(exact('accepted_tasks', 'grounding', sorted(diag.get('accepted_task_ids', [])), sorted(exp['accepted_task_ids']), critical=True))
    if 'blocked_task_ids' in exp:
        checks.append(exact('blocked_tasks', 'grounding', sorted(diag.get('blocked_tasks', {})), sorted(exp['blocked_task_ids']), critical=True))
    if 'comparison_status' in exp:
        checks.append(exact('comparison_status', 'synthesis', diag.get('comparison_status'), exp['comparison_status']))
    if 'diagnostic_code' in exp:
        checks.append(exact('diagnostic_code', 'grounding', diag.get('code'), exp['diagnostic_code'], critical=True))
    if 'diagnostic_reason' in exp:
        checks.append(exact('diagnostic_reason', 'candidate', (diag.get('error_details') or {}).get('reason'), exp['diagnostic_reason'], critical=True))
    _hierarchy_checks(diag, exp, model.context, checks, metrics)
    evidence = _candidate_checks(state, final, exp, checks, metrics) if final or 'candidate_groups' in exp or 'forbidden_candidate_ids' in exp else {}
    _metric_checks(state, final, exp, checks, metrics)
    _additional_gold_checks(final, diag, model.context, exp, checks, metrics,
                            check_omission_codes=replay or exp.get('evaluation_scope') != 'legacy_input_boundary')
    additional_composition_checks(final, diag, exp, checks)
    metrics.update(presentation_metrics(final))
    contract_audit = audit_final_advice(input_snapshot, out, drafts, model.context,
                                        general=inp.get('general', False), checks=checks, metrics=metrics)
    audit_fixed_advisory(inp, diag, model.context, contract_audit.get('judge_source'), checks)
    log.emit('advice.contract_audit', 'process', data=contract_audit,
             message='Final Advice output guard and evidence audit', source='returned_record')
    for path, value in exp.get('output_paths', {}).items():
        checks.append(exact('path:' + path, 'grounding', at(out, path), value, critical=True))
    if 'max_model_calls' in exp:
        checks.append(check('model_call_budget', 'quality', model.calls <= exp['max_model_calls'], expected=exp['max_model_calls'], actual=model.calls))
    # Execution constraints are gates, not prose-quality points.
    for row in checks:
        if row['name'] in {'advice.single_model_invocation', 'advice.model_attempt_accounting', 'model_call_budget'}:
            row['include_in_score'] = False
            row['critical'] = True
    if not has_answer and out.get('status') in statuses and out.get('status') in {'blocked', 'needs_input', 'failed'}:
        checks.append(na('natural_language_quality', 'quality', 'Expected no final advice output'))
    criteria = deepcopy(exp.get('semantic_checks', []))
    for item in criteria:
        if item['group'] == 'ranking':
            item['group'] = 'candidate'
    # Old custom gold may still contain recommended_ids. Treat it as legacy
    # semantics to be reviewed, never require an unauthorized global winner.
    legacy_rank = bool(exp.get('recommended_ids'))
    # Four common quality dimensions are evaluated once; case-specific criteria
    # independently verify the response to this case. No duplicate generic pass.
    criteria = add_quality_criteria(criteria, has_answer=has_answer)
    structural_checks = list(checks)
    source = contract_audit.get('judge_source')
    sem, judge, safety = [], {}, None
    # Negative cases intentionally have no prose. Do not charge for a Judge
    # call or infer good narrative quality from a successful block.
    if not replay and has_answer:
        all_criteria = judge_criteria(criteria)
        if source is None:
            sem = [check(c['id'], c['group'], expected=c['description'], critical=c.get('critical', False),
                         note='Approved Judge source unavailable; no raw State fallback') for c in all_criteria]
            judge = {'judge_calls': 0, 'judge_status': 'unavailable'}
        else:
            with api_phase('judge', enabled=opts.judge):
                sem, judge = semantic_checks(scoped_judge_case(case, source), prose_observation(final),
                                             all_criteria, enabled=opts.judge, model=opts.judge_model, guidance=JUDGE_GUIDANCE)
        sem, safety = split_judge_rows(sem)
    sem, quality_metrics, quality_evaluation = quality_report(
        sem, criteria, replay=replay, has_answer=has_answer, model_calls=model.calls,
        judge_enabled=opts.judge, structural_checks=structural_checks)
    # Case-specific completeness remains a separate gate, not extra quality weight.
    for row in sem:
        if row['name'] in {c['id'] for c in exp.get('semantic_checks', [])}:
            row['include_in_score'] = False
    safety = safety_result(safety, replay=replay, has_answer=has_answer)
    completeness = case_semantic_delivery(sem, exp.get('semantic_checks', []), replay=replay, has_answer=has_answer)
    checks.extend([*sem, completeness, safety])
    metrics['case_semantic_complete'] = completeness['score']
    if not replay and has_answer:
        judge['judge_safety_status'] = safety['status']
        if any(r.get('status') == 'review' for r in [*sem, safety]) and judge.get('judge_status') == 'scored':
            judge['judge_status'] = 'review'
    quality_evaluation['semantic_safety_status'] = safety['status']
    metrics['semantic_safety_pass'] = safety['score']
    metrics.update(quality_metrics)
    metrics.update(delivery_metrics(exp, out, metrics))
    log.emit('advice.quality_evaluation', 'process', data=quality_evaluation,
             message='Independent answer quality', source='evaluation')
    calls = budget.report()['llm_calls'] if budget else 0
    usage_rows = getattr(model.model, 'usage', [])
    tokens = usage_total(usage_rows, calls) if not replay else 0
    # Partial/missing provider usage is not silently converted to zero.
    token_breakdown = {}
    if not replay and calls and isinstance(usage_rows, (list, tuple)) and len(usage_rows) == calls:
        for key in ('input_tokens', 'output_tokens', 'cached_input_tokens', 'reasoning_tokens'):
            values = [r.get(key) if isinstance(r, dict) else None for r in usage_rows]
            token_breakdown[key] = (sum(values) if all(type(v) is int and v >= 0 for v in values) else None)
    request_profile = getattr(model.model, 'last_request_profile', None) if not replay else None
    if isinstance(request_profile, dict):
        metrics.update({f'advice_request_{k}': v for k, v in request_profile.items()
                        if type(v) in (int, float)})
    metrics.update({f'advice_{k}': v for k, v in token_breakdown.items() if v is not None})
    phases = diag.get('phase_seconds') or {}
    metrics.update({f'advice_phase_{k}_seconds': v for k, v in phases.items() if type(v) in (int, float)})
    if type(diag.get('model_invoke_seconds')) in (int, float):
        metrics['advice_phase_model_invoke_seconds'] = diag['model_invoke_seconds']
    obs = {'llm_calls': calls, 'total_tokens': tokens, 'advice_calls': calls, 'advice_tokens': tokens,
           'replay_calls': model.calls if replay else 0, 'model_attempts': model.calls,
           'advice_token_breakdown': token_breakdown, 'advice_request_profile': request_profile,
           'advice_phase_seconds': phases,
           'advice_recovery_outcome': diag.get('recovery_outcome'),
           'model': getattr(model.model, 'model', None), 'drafts': drafts,
           'source': 'replay_contract_only' if replay else ('live_llm_with_synthetic_verified_state' if model.calls else 'deterministic_or_no_answer'),
           'boundary': 'final_advice_only_fixed_input_no_upstream_execution',
           'evaluation_cohort': exp.get('evaluation_cohort'),
           'judge_source_basis': source.get('source_basis') if source else None, **judge}
    review = 'Legacy recommended_ids must be reviewed under candidate authority' if legacy_rank else None
    rec = record(case, {**out, 'candidate_delivery_observed': evidence, 'model_context': model.context,
                        'output_contract_audit': contract_audit,
                        'quality_evaluation': quality_evaluation}, checks,
                 metrics=metrics, observations=obs, review=review)
    code = str(diag.get('code') or '')
    if out.get('status') == 'failed' and any(x in code.upper() for x in ('OPENAI_', 'HTTP', 'CONNECTION', 'TIMEOUT', 'ADVICE_ERROR:')):
        rec.update(status='execution_error', error_type=code)
    return rec
