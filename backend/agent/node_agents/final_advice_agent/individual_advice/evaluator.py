"""Request-local template evaluation. Only the native resolver grants evidence access."""
from __future__ import annotations
from collections import Counter
from .registry import REGISTRY, strategy_for


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def identifier(value):
    return isinstance(value, str) and bool(value) and value.strip() == value


def template_selection(state):
    gate = obj(obj(state.get('workflow_report')).get('template_gate'))
    selected = gate.get('template_id')
    selected = selected if identifier(selected) and selected in REGISTRY else None
    direct = selected if gate.get('decision') == 'direct' else None
    hints = [x for x in rows(gate.get('continuity_template_ids')) if identifier(x) and x in REGISTRY]
    if selected:
        hints.insert(0, selected)
    return direct, list(dict.fromkeys(hints))


def verified_bindings(state, stage, direct, hints):
    """Optional authoritative task mapping; never parse task names or objectives.

    A single direct selection is a stage-level recipe, not evidence of finer
    node-template bindings. Guided selections are hints only. A stale/malformed
    explicit map falls back to unbound task evaluation, not another guess.
    """
    ids = stage['task_ids']
    plan = obj(state.get('execution_plan'))
    report = obj(state.get('workflow_report'))
    raw = report.get('advice_template_bindings')
    if raw is not None:
        binding = obj(raw)
        records = rows(binding.get('bindings'))
        tasks = {t['task_id']: t for t in rows(plan.get('tasks')) if isinstance(t, dict) and identifier(t.get('task_id'))}
        groups, seen, instances = [], set(), set()
        valid = bool(records and type(binding.get('plan_revision')) is int
                     and binding['plan_revision'] == plan.get('revision')
                     and identifier(state.get('turn_id')) and binding.get('turn_id') == state['turn_id']
                     and (not state.get('consultation_id') or binding.get('consultation_id') == state['consultation_id']))
        if valid:
            for record in records:
                r = obj(record)
                sid, tid, bound, instance = r.get('scenario_id'), r.get('template_id'), r.get('task_ids'), r.get('template_instance_id')
                if ('scenario_id' not in r or not identifier(tid) or tid not in REGISTRY or not identifier(instance)
                        or instance in instances or not isinstance(bound, list) or not bound
                        or not all(identifier(t) and t in tasks and tasks[t].get('scenario_id') == sid for t in bound)
                        or len(set(bound)) != len(bound) or seen.intersection(bound)):
                    valid = False
                    break
                instances.add(instance)
                seen.update(bound)
                if sid == stage['scenario_id']:
                    groups.append({'template_id': tid, 'template_instance_id': instance,
                                   'task_ids': list(bound), 'binding': 'explicit'})
        # Unbound shared public facts are permitted; they are supplied by the
        # layout's declared dependency closure, never by the optional map.
        expected = {tid for tid, t in tasks.items() if t.get('scenario_id') is not None or not rows(obj(state.get('scenario_state')).get('scenarios'))}
        if valid and expected <= seen and set(ids) == {tid for g in groups for tid in g['task_ids']} and groups:
            return groups
        binding_mode = 'unbound_invalid_explicit'
    else:
        if direct and len(hints) <= 1:
            return [{'template_id': direct, 'template_instance_id': None, 'task_ids': ids, 'binding': 'direct_stage'}]
        binding_mode = 'unbound'
    return [{'template_id': None, 'template_instance_id': None, 'task_ids': [tid] if tid else [], 'binding': binding_mode}
            for tid in (ids or [None])]


def candidate_rows(resolved, scope):
    """Native search sequence and verified conditions, NOT an inferred global rank."""
    groups = {}
    for key, item in resolved.items.items():
        p, c = item['payload'], item['context']
        tid = p.get('source_task_id')
        if item['kind'] != 'C' or tid not in scope:
            continue
        out = resolved.accepted.get(tid, {})
        if obj(out.get('data')).get('mode') not in ('recommendations', 'mixed'):
            continue
        group = groups.setdefault(tid, {'task_id': tid, 'scenario_id': c.get('scenario_id'),
                                       'order': 'native_search_order_not_global_rank', 'candidates': []})
        eligibility = obj(c.get('eligibility')).get('status')
        availability = c.get('availability')
        group['candidates'].append({'ref': key, 'eligibility': eligibility, 'availability': availability,
                                    'condition_status': 'catalog_eligible_active' if eligibility == 'eligible' and availability == 'active' else 'conditional'})
    return list(groups.values())


def _coverage(resolved, scope, refs, *, general=False):
    accepted = {tid: out['run_id'] for tid, out in resolved.accepted.items() if tid in scope}
    missing = [tid for tid in scope if tid not in accepted and tid not in resolved.excluded]
    blocked = {tid: code for tid, code in resolved.blocked.items() if tid in scope}
    omissions = [x for x in resolved.omissions if x.get('task_id') in scope]
    excluded = [tid for tid in scope if tid in resolved.excluded]
    outcomes = [o for o in resolved.outcomes if o.get('source_task_id') in scope]
    # Track usability per task, not merely per stage. One successful task
    # must not conceal another accepted task that produced no usable evidence.
    usable_tasks = {resolved.items[k]['payload'].get('source_task_id') for k in refs}
    usable_tasks.update(o.get('source_task_id') for o in outcomes)
    unusable = [tid for tid in scope if tid in accepted and tid not in usable_tasks]
    # A completed no-match/partial search is useful evidence of its scope, not
    # proof that a candidate exists.
    usable = bool(refs or outcomes)
    if not accepted or not usable:
        status = 'completed' if general and not scope else 'blocked'
    else:
        status = 'partial' if missing or blocked or omissions or unusable or any(o.get('outcome') != 'found' for o in outcomes) else 'completed'
    return {'status': status, 'accepted_runs': accepted, 'blocked': blocked, 'omissions': omissions,
            'excluded_task_ids': excluded, 'unaccepted_task_ids': [tid for tid in scope if tid not in accepted],
            'missing_task_ids': missing, 'unusable_task_ids': unusable, 'reference_counts': dict(Counter(resolved.items[k]['kind'] for k in refs))}


def evaluate_stage(state, resolved, stage):
    direct, hints = template_selection(state)
    own, shared = stage['task_ids'], stage['shared_task_ids']
    scope = list(dict.fromkeys(own + shared))
    refs = [k for k, v in resolved.items.items() if v['payload'].get('source_task_id') in scope]
    coverage = _coverage(resolved, scope, refs, general=resolved.general)
    # Existing stage scope is strict. Per-template evaluation has access only
    # to declared shared dependencies of that template's tasks, not every fact.
    tasks = {t['task_id']: t for t in rows(obj(state.get('execution_plan')).get('tasks'))}
    evaluations = []
    for group in verified_bindings(state, stage, direct, hints):
        spec = strategy_for(group['template_id'])
        pending = list(group['task_ids'])
        closure = set(pending)
        while pending:
            for dep in tasks.get(pending.pop(), {}).get('depends_on', []):
                if dep in scope and dep not in closure:
                    closure.add(dep)
                    pending.append(dep)
        group_scope = [tid for tid in scope if tid in closure]
        group_refs = [k for k in refs if resolved.items[k]['payload'].get('source_task_id') in closure]
        checked = _coverage(resolved, group_scope, group_refs, general=resolved.general)
        evaluations.append({**group, 'strategy': spec.id, 'guidance': spec.guidance,
                            'dependency_task_ids': [tid for tid in group_scope if tid not in group['task_ids']],
                            'refs': group_refs, 'status': checked['status'],
                            'missing_task_ids': checked['missing_task_ids'],
                            'unusable_task_ids': checked['unusable_task_ids'],
                            'reference_counts': checked['reference_counts']})
    return {**stage, **coverage, 'template_hints': hints,
            'hint_guidance': [{'template_id': tid, 'guidance': strategy_for(tid).guidance} for tid in hints],
            'evaluations': evaluations, 'candidate_groups': candidate_rows(resolved, set(own)), 'refs': refs}
