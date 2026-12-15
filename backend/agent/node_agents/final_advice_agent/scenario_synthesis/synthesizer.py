"""Scenario assembly and identity/coverage checks, independent of prose generation."""
from __future__ import annotations
from importlib import import_module
from ..individual_advice.evaluator import evaluate_stage, identifier, obj, rows, template_selection

NATIVE_MODULE = 'agent.supervisor.scenario_planning.advice_flow'
REGISTRY_MODULE = 'agent.supervisor.scenario_planning.registry'


def optional_module(name):
    try:
        return import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name and (exc.name == name or name.startswith(exc.name + '.')):
            return None
        raise


def native_module():
    return optional_module(NATIVE_MODULE)


def guidance_only(template_ids):
    registry = optional_module(REGISTRY_MODULE)
    if registry is not None and callable(getattr(registry, 'draft_only', None)):
        return any(registry.draft_only(tid) for tid in template_ids)
    # Legacy Supervisor has no scenario registry. Preserve the v0.6
    # restrictions for those IDs if a caller supplies them anyway.
    return bool(set(template_ids) & {'goal_debt_allocation', 'goal_funding_comparison'})


def legacy_layout(state):
    """Pre-v0.6 layout from the already resolver-validated plan."""
    tasks = rows(obj(state.get('execution_plan')).get('tasks'))
    scenarios = rows(obj(state.get('scenario_state')).get('scenarios'))
    by_id = {t['task_id']: t for t in tasks}
    if not scenarios:
        return [{'stage_id': 'advice_single', 'kind': 'single', 'scenario_id': None,
                 'task_ids': list(by_id), 'shared_task_ids': [], 'depends_on': []}]
    stages = []
    for s in scenarios:
        sid = s['id']
        own = [t['task_id'] for t in tasks if t.get('scenario_id') == sid]
        seen, pending = set(), list(own)
        while pending:
            tid = pending.pop()
            if tid not in seen:
                seen.add(tid)
                pending.extend(d for d in by_id[tid]['depends_on'] if d in by_id)
        shared = [tid for tid in by_id if tid in seen and by_id[tid].get('scenario_id') is None]
        stages.append({'stage_id': 'advice:' + sid, 'kind': 'scenario', 'scenario_id': sid,
                       'task_ids': own, 'shared_task_ids': shared, 'depends_on': []})
    return stages


def evaluate(state, resolved, comparison):
    native = native_module()
    layout = None
    layout_error = False
    if native is not None:
        try:
            layout = native.describe_advice_flow(state.get('scenario_state'), state.get('execution_plan'))
            stages = layout['individual_stages']
        except (ValueError, TypeError, KeyError):
            # Diagnostic only. The orchestrator will block this invalid layout
            # rather than send potentially unauthorized shared evidence to LLM.
            stages = legacy_layout(state)
            for stage in stages:
                if stage['scenario_id'] is not None:
                    stage['shared_task_ids'] = []
            layout_error = True
    else:
        stages = legacy_layout(state)
    branches = [evaluate_stage(state, resolved, stage) for stage in stages]
    _, hints = template_selection(state)
    scenario_policy = 'native_validated'
    # The uploaded v0.6 marks these as guidance-only. Never use their draft
    # allocation points as executable/recommended alternatives, even if a
    # caller accidentally published an unvalidated plan. Legacy custom
    # plans without those selected IDs are unaffected.
    selected_ids = list(dict.fromkeys(hints + [e['template_id'] for b in branches for e in b['evaluations'] if e['template_id']]))
    if resolved.scenarios and guidance_only(selected_ids):
        scenario_policy = 'guidance_only'
    synthesis = {'mode': 'single', 'coverage': 'not_required', 'native_contract': 'not_required',
                 'metric_comparison': 'not_requested', 'ranking_authorized': False,
                 'execution_policy': scenario_policy, 'incomplete_stages': [], 'missing_stages': []}
    if len(branches) > 1:
        incomplete = [b['stage_id'] for b in branches if b['status'] != 'completed']
        synthesis.update(mode='scenario_then_synthesis', coverage='partial' if incomplete else 'all_branch_outputs_present',
                         incomplete_stages=incomplete, native_contract='legacy_unavailable' if native is None else 'identity_unavailable',
                         metric_comparison=(comparison or {}).get('status', 'not_requested'), metric_comparison_only=True)
        if native is not None and not layout_error:
            cid, turn, revision = state.get('consultation_id'), state.get('turn_id'), obj(state.get('execution_plan')).get('revision')
            # Pre-session callers historically did not carry consultation_id.
            # Native resolver already validated current revision/run/scenario;
            # preserve verified numerical rows but do not claim session proof.
            if identifier(cid) and identifier(turn):
                handoff = {**layout, 'consultation_id': cid, 'turn_id': turn, 'branch_inputs': branches}
                branch_outputs = [{'stage_id': b['stage_id'], 'scenario_id': b['scenario_id'], 'plan_revision': revision,
                                   'consultation_id': cid, 'turn_id': turn, 'status': b['status'],
                                   'advice': {'refs': b['refs'], 'evaluations': b['evaluations']} if b['status'] in ('completed', 'partial') and b['accepted_runs'] else None,
                                   'source_runs': b['accepted_runs']} for b in branches]
                try:
                    proof = native.prepare_synthesis(handoff, branch_outputs)
                except (ValueError, TypeError, KeyError):
                    synthesis.update(native_contract='identity_or_coverage_rejected', coverage='partial',
                                     incomplete_stages=[b['stage_id'] for b in branches])
                else:
                    synthesis.update(native_contract='validated', coverage=proof['coverage'],
                                     incomplete_stages=proof['incomplete_stages'], missing_stages=proof['missing_stages'])
    if layout_error:
        synthesis.update(native_contract='layout_rejected', coverage='partial', metric_comparison='not_requested',
                         incomplete_stages=[b['stage_id'] for b in branches])
    if scenario_policy == 'guidance_only':
        synthesis.update(coverage='partial', metric_comparison='not_requested')
    return {'schema_version': 'final_advice.hierarchy.v2', 'branches': branches, 'synthesis': synthesis,
            'candidate_policy': 'preserve_native_order_and_all_verified_recommendation_candidates'}


def context_view(analysis):
    """Only validated reference keys, guidance, statuses; no raw state/profiles."""
    return {'schema_version': analysis['schema_version'], 'synthesis': analysis['synthesis'],
            'candidate_policy': analysis['candidate_policy'],
            'branches': [{k: b[k] for k in ('stage_id', 'scenario_id', 'status', 'shared_task_ids', 'template_hints',
                                          'hint_guidance', 'evaluations', 'candidate_groups', 'unaccepted_task_ids')}
                         for b in analysis['branches']]}
