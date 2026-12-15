"""Plan and result boundaries for future per-strategy Final Advice.

These are routing/identity contracts, not additional specialist tasks or an
implementation of the Final Advice model. The existing graph remains the publisher.
"""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy

MAX_SCENARIOS = 3
MAX_TASKS = 12


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _identifier(value):
    return isinstance(value, str) and bool(value) and value.strip() == value


def describe_advice_flow(scenario_state, execution_plan):
    """Describe single or branch-then-synthesis stages from the *actual* plan.

    A template's draft can be described, but the result is not authority to run
    any specialist or Advice stage. No branching merely because candidates are
    numerous. Shared input is limited to explicitly depended-on public facts.
    """
    scenarios = (scenario_state or {}).get('scenarios') or []
    tasks = (execution_plan or {}).get('tasks') or []
    _require(isinstance(scenarios, list) and len(scenarios) <= MAX_SCENARIOS, 'INVALID_SCENARIOS')
    _require(isinstance(tasks, list) and len(tasks) <= MAX_TASKS, 'INVALID_TASKS')
    _require(all(isinstance(s, dict) and _identifier(s.get('id')) and _identifier(s.get('label')) for s in scenarios), 'INVALID_SCENARIO')
    sids = [s['id'] for s in scenarios]
    _require(len(set(sids)) == len(sids), 'DUPLICATE_SCENARIO')
    _require(all(isinstance(t, dict) and _identifier(t.get('task_id'))
                 and t.get('agent') in {'product', 'policy', 'fund'}
                 and (t.get('scenario_id') is None or t.get('scenario_id') in sids)
                 and isinstance(t.get('depends_on'), list) for t in tasks), 'INVALID_TASK')
    by_id = {t['task_id']: t for t in tasks}
    _require(len(by_id) == len(tasks), 'DUPLICATE_TASK')
    for t in tasks:
        deps = t['depends_on']
        _require(all(_identifier(d) and d in by_id and d != t['task_id'] for d in deps)
                 and len(deps) == len(set(deps)), 'INVALID_DEPENDENCY')
        _require(all(by_id[d].get('scenario_id') in {None, t.get('scenario_id')} for d in deps), 'CROSS_SCENARIO_DEPENDENCY')
        if sids and t.get('scenario_id') is None:
            spec = t.get('search_spec') or {}
            _require(t['agent'] in {'product','policy'} and spec.get('mode') == 'facts'
                     and bool(spec.get('targets')) and not spec.get('semantic_query')
                     and all(isinstance(x,dict) and not str(x.get('kind','')).startswith(('holding','liability','enrollment')) for x in spec['targets']), 'SHARED_TASK_NOT_PUBLIC_FACTS')
    # Collect dependency closures, reject cycles without relying on task order.
    closures = {}
    active = set()
    def ancestors(tid):
        if tid in closures:
            return closures[tid]
        _require(tid not in active, 'CYCLIC_PLAN')
        active.add(tid)
        result = set()
        for dep in by_id[tid]['depends_on']:
            result.add(dep)
            result.update(ancestors(dep))
        active.remove(tid)
        closures[tid] = result
        return result
    for tid in by_id:
        ancestors(tid)
    revision = (execution_plan or {}).get('revision')
    if not scenarios:
        stages = [{'stage_id':'advice_single','kind':'single','scenario_id':None,
                   'task_ids':list(by_id),'shared_task_ids':[],'depends_on':[]}]
    else:
        stages = []
        for sid in sids:
            own = [t['task_id'] for t in tasks if t.get('scenario_id') == sid]
            _require(bool(own), 'SCENARIO_WITHOUT_TASKS')
            needed = set().union(*(closures[tid] for tid in own))
            shared = [tid for tid in by_id if tid in needed and by_id[tid].get('scenario_id') is None]
            stages.append({'stage_id':'advice:'+sid,'kind':'scenario','scenario_id':sid,
                           'task_ids':own,'shared_task_ids':shared,'depends_on':[]})
        # Match the existing rule: common tasks are justified by at least two branches.
        for t in tasks:
            if t.get('scenario_id') is None:
                _require(sum(t['task_id'] in s['shared_task_ids'] for s in stages)>=2, 'UNJUSTIFIED_SHARED_TASK')
    aggregation = None
    if len(sids) > 1:
        aggregation = {'stage_id':'advice_synthesis','kind':'synthesis','scenario_id':None,
                       'depends_on':[s['stage_id'] for s in stages],
                       'comparison_policy':'verified_compatible_metrics_only',
                       'require_branch_limitations':True,
                       'allow_rank_on_missing_or_incomparable':False}
    return {'schema_version':'supervisor.advice_flow.v1','plan_revision':revision,
            'mode':'scenario_then_synthesis' if aggregation else 'single',
            'individual_stages':stages,'synthesis_stage':aggregation,
            'execution_authorized':False}


def _handoff_from_resolved(state, resolved):
    """Internal assembly; resolved must be the output of native resolve_state.

    The public entry point performs that resolver call. Never accept a browser
    supplied `accepted` list as proof. Branches share only declared dependencies.
    """
    layout=describe_advice_flow(state.get('scenario_state'),state.get('execution_plan'))
    plan=state.get('execution_plan') or {}
    revision=plan.get('revision')
    tasks={t['task_id']:t for t in plan.get('tasks',[])}
    scenario_by_id={s['id']:s for s in (state.get('scenario_state') or {}).get('scenarios',[])}
    accepted=resolved.accepted
    _require(isinstance(accepted,Mapping) and set(accepted)<=set(tasks),'UNKNOWN_ACCEPTED_RESULT')
    if tasks:
        _require(type(revision) is int and revision>=1,'INVALID_PLAN_REVISION')
    for tid, out in accepted.items():
        task=tasks[tid]
        _require(isinstance(out,dict) and out.get('task_id')==tid and _identifier(task.get('run_id'))
                 and out.get('run_id')==task['run_id'] and type(out.get('plan_revision')) is int
                 and out['plan_revision']==revision and 'scenario_id' in out
                 and out['scenario_id']==task.get('scenario_id') and out.get('status')=='completed', 'STALE_ACCEPTED_RESULT')
    stages=[]
    for stage in layout['individual_stages']:
        scope_ids=stage['task_ids']+stage['shared_task_ids']
        scope=set(scope_ids)
        runs={tid:accepted[tid]['run_id'] for tid in scope_ids if tid in accepted}
        stage_input={**deepcopy(stage), 'plan_revision':revision,
                     'scenario':deepcopy(scenario_by_id.get(stage['scenario_id'])),
                     'accepted_runs':runs,
                     'verified_results':{tid:deepcopy(accepted[tid]) for tid in runs},
                     'verified_reviews':{tid:deepcopy(state['review_results'][tid]) for tid in runs if tid in (state.get('review_results') or {})},
                     'blocked':{tid:deepcopy(code) for tid,code in resolved.blocked.items() if tid in scope},
                     'excluded':{tid:deepcopy(code) for tid,code in resolved.excluded.items() if tid in scope},
                     'omissions':[deepcopy(x) for x in resolved.omissions if x.get('task_id') in scope],
                     'unaccepted_task_ids':[tid for tid in scope_ids if tid not in accepted],
                     'intent':deepcopy(resolved.intent), 'question':resolved.question}
        # Do not claim that having some accepted results means the whole branch
        # is complete or comparable. The existing resolver/guard own that.
        stage_input['input_status']='available' if runs else 'general' if not scope_ids and resolved.general else 'unavailable'
        stages.append(stage_input)
    return {**layout, 'branch_inputs':stages,
            'consultation_id':state.get('consultation_id'), 'turn_id':state.get('turn_id')}


def build_advice_handoff(state, *, general=False):
    """Future Final Advice adapter: reuse the current acceptance/evidence resolver.

    No edits to MainState, no Advice execution and no additional LLM calls. A
    pending approval/question is rejected by the existing resolver. The caller
    must bind the real, authenticated state and keep these inputs request-local.
    """
    from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state
    return _handoff_from_resolved(state,resolve_state(state,general=general))


def prepare_synthesis(handoff, branch_outputs):
    """Check identity/coverage of future branch Advice results, not their prose.

    Caller must run each branch through the actual Final Advice output validator;
    this function does not establish financial correctness or author a ranking.
    Branches may finish partially; never erase failures or use stale revisions.
    """
    synthesis=handoff.get('synthesis_stage')
    if synthesis is None:
        _require(not branch_outputs, 'SYNTHESIS_NOT_REQUIRED')
        return None
    _require(_identifier(handoff.get('consultation_id')) and _identifier(handoff.get('turn_id'))
             and type(handoff.get('plan_revision')) is int and handoff['plan_revision']>=1, 'INVALID_SYNTHESIS_IDENTITY')
    expected={s['stage_id']:s for s in handoff['branch_inputs']}
    _require(isinstance(branch_outputs,list) and len(branch_outputs)<=len(expected),'INVALID_BRANCH_ADVICE')
    allowed={'completed','partial','blocked','failed','needs_input'}
    result={}
    for row in branch_outputs:
        keys={'stage_id','scenario_id','plan_revision','consultation_id','turn_id','status','advice','source_runs'}
        _require(isinstance(row,dict) and set(row)==keys,'INVALID_BRANCH_ADVICE')
        sid=row['stage_id']
        _require(_identifier(sid) and sid in expected and sid not in result,'UNKNOWN_OR_DUPLICATE_BRANCH_ADVICE')
        stage=expected[sid]
        _require(row['scenario_id']==stage['scenario_id'] and type(row['plan_revision']) is int and row['plan_revision']==handoff['plan_revision']
                 and row['consultation_id']==handoff['consultation_id'] and row['turn_id']==handoff['turn_id']
                 and row['source_runs']==stage['accepted_runs'] and row['status'] in allowed,'STALE_OR_MISMATCHED_BRANCH_ADVICE')
        usable=row['status'] in {'completed','partial'}
        _require((usable and bool(row['advice']) and bool(stage['accepted_runs'])) or (not usable and row['advice'] is None),'INVALID_BRANCH_ADVICE_PAYLOAD')
        result[sid]=deepcopy(row)
    missing=[sid for sid in expected if sid not in result]
    not_complete=[sid for sid,row in result.items() if row['status']!='completed']
    for sid,row in result.items():
        stage=expected[sid]
        if stage['blocked'] or stage['omissions'] or stage['unaccepted_task_ids']:
            if sid not in not_complete:not_complete.append(sid)
    return {'stage_id':synthesis['stage_id'],'plan_revision':handoff['plan_revision'],
            'consultation_id':handoff['consultation_id'],'turn_id':handoff['turn_id'],
            'branch_advice':[result[sid] for sid in expected if sid in result],
            'missing_stages':missing,'incomplete_stages':not_complete,
            'coverage':'partial' if missing or not_complete else 'all_branch_outputs_present',
            # Complete identity/coverage is not proof of compatible numerical bases.
            'requires_native_comparability_check':True,
            'ranking_authorized':False}
