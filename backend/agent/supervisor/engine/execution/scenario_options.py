"""Accept one scenario plus explicitly scoped optional ordinary templates.

This is not a second selector. Extra work is materialized by the server only
on a native submit_plan that passes the existing validators. Unsupported,
protected and guidance-only routes never acquire new execution authority.
"""
from copy import deepcopy
from dataclasses import dataclass

from agent.supervisor.engine.semantic_contracts import ContractError
from agent.supervisor.planning.scenarios.composition import CORE, OPTIONS
from agent.supervisor.planning.scenarios.registry import is_strategy


PREFIX = 'scenario_extra_'


@dataclass(frozen=True)
class Option:
    template_id: str
    branch_id: str
    quote: str
    facts: dict


def resolve_options(selections, *, excluded_agents=(), reference='', allow=True):
    """Same contract for real and injected Decision Models. No network/LLM."""
    choices = tuple(selections)
    strategies = [s for s in choices if is_strategy(s.template_id)]
    scoped = [s for s in choices if s.scenario_branch]
    if not strategies:
        if scoped:
            raise ContractError('SCENARIO_OPTION_WITHOUT_SCENARIO')
        return ()
    if len(strategies) != 1 or strategies[0].scenario_branch:
        raise ContractError('SCENARIO_SELECTION_CONFLICT')
    scenario = strategies[0].template_id
    others = [s for s in choices if s is not strategies[0]]
    if not others:
        return ()
    if not allow or reference or scenario not in OPTIONS:
        raise ContractError('SCENARIO_OPTION_ROUTE_UNSUPPORTED')
    # These leaf work units are supplementary public information only; no
    # independent personal budget, references or cross-branch monetary inputs.
    from agent.supervisor.planning.tasks.info_catalog import verify_info
    from agent.supervisor.planning.tasks.lookup_catalog import parse_lookup
    excluded = {e['agent'] for e in excluded_agents}
    result = []
    for s in others:
        tid, sid = s.template_id, s.scenario_branch
        if tid not in OPTIONS[scenario].get(sid, ()):
            raise ContractError('SCENARIO_OPTION_NOT_ALLOWED')
        if s.reference or s.memory_policy not in ('', 'none'):
            raise ContractError('SCENARIO_OPTION_REFERENCE_UNSUPPORTED')
        # Do not silently lose a constraint by compiling only the quote.
        # Exclusions and preferences requiring plan changes stay on legacy paths.
        if any(c.get('strength') == 'excluded' or c.get('quote', '') not in s.quote
               for c in s.constraints):
            raise ContractError('SCENARIO_OPTION_CONSTRAINT_UNSUPPORTED')
        agent = 'policy' if tid.startswith('policy_') else 'product'
        if agent in excluded:
            raise ContractError('SCENARIO_OPTION_EXCLUDED_AGENT')
        verified = (parse_lookup(s.quote, scoped=True) if tid.endswith('_facts_lookup') else
                    verify_info(s.quote, {'template_id': tid, **(s.info or {})}))
        if not verified or verified[0] != tid:
            raise ContractError('SCENARIO_OPTION_UNGROUNDED')
        kinds = (verified[1].get('info_product_types') or {}).get('value') or []
        if 'loan' in kinds and ('전세' not in s.quote or any(x in s.quote for x in ('신용대출', '주택담보', '주담대'))):
            raise ContractError('SCENARIO_OPTION_LOAN_SCOPE_UNSUPPORTED')
        result.append(Option(tid, sid, s.quote, deepcopy(verified[1])))
    return tuple(result)


def option_view(options):
    return [{'template_id': o.template_id, 'scenario_id': o.branch_id, 'quote': o.quote}
            for o in options]


def _expected_tasks(options):
    from agent.supervisor.planning.tasks.compiler import compile_template
    result = []
    for option in options:
        plan = compile_template(option.template_id, option.quote, option.facts)
        tasks = plan['execution_plan']['tasks']
        if plan.get('scenario_state') or not tasks or plan.get('execution_blocker'):
            raise ContractError('SCENARIO_OPTION_INVALID_LEAF')
        for task in tasks:
            if (task.get('agent') not in ('product', 'policy') or task.get('scenario_id') is not None
                    or task.get('depends_on') or task.get('candidate_source_task_id')):
                raise ContractError('SCENARIO_OPTION_INVALID_LEAF_TASK')
            spec = task.get('search_spec') or {}
            if spec.get('mode') != 'facts' and option.template_id not in {'policy_search', 'product_search'}:
                raise ContractError('SCENARIO_OPTION_INVALID_SEARCH_MODE')
            t = deepcopy(task)
            t['task_id'] = f'{PREFIX}{option.branch_id}_{option.template_id}_{task["task_id"]}'
            t['scenario_id'] = option.branch_id
            t['objective'] += (' 해당 분기의 별도 공개 보조정보 조회이며 비교용 원금·금리·지원금·자격을 변경하거나 확정하지 않음.'
                               ' 사용자 추가 요청 원문: ' + option.quote)
            result.append(t)
    if len({t['task_id'] for t in result}) != len(result):
        raise ContractError('SCENARIO_OPTION_DUPLICATE_TASK')
    return result


def _covers_facts(existing, extra):
    """Reuse an identical verified public lookup; never merge distinct purposes."""
    if existing.get('agent') != extra['agent'] or existing.get('scenario_id') != extra['scenario_id']:
        return False
    a, b = existing.get('search_spec') or {}, extra.get('search_spec') or {}
    if a.get('mode') != 'facts' or b.get('mode') != 'facts' or existing.get('depends_on'):
        return False
    # Exact targets and all explicitly requested fields are necessary. When
    # fields are unspecified the whole lookup remains independent.
    fields = b.get('fact_fields') or []
    # No other search constraints may differ; do not conflate filtered facts.
    other_a = {k: v for k, v in a.items() if k not in ('fact_fields', 'planning')}
    other_b = {k: v for k, v in b.items() if k not in ('fact_fields', 'planning')}
    return bool(fields and other_a == other_b and set(fields) <= set(a.get('fact_fields') or []))


def _core_complete(tid, scenarios, tasks, excluded):
    """For new optional routes, require canonical branches and mandatory roles.

    Native trusted paths without extras retain their prior behavior. Excluded
    agents are never overridden; an incompatible extra route is rejected.
    """
    ids = tuple(b.branch_id for b in CORE[tid])
    actual = [s.get('id') for s in scenarios]
    if len(actual) != len(ids) or set(actual) != set(ids):
        raise ContractError('SCENARIO_OPTION_BRANCH_LAYOUT_MISMATCH')
    core_agents = {'fund'}
    units = {s.template_id for branch in CORE[tid] for s in branch.steps}
    if units & {'contract_terms_lookup', 'loan_candidate_search', 'savings_candidate_search', 'deposit_candidate_search'}:
        core_agents.add('product')
    if 'policy_candidate_search' in units:
        core_agents.add('policy')
    if any(t.get('agent') not in core_agents for t in tasks):
        raise ContractError('SCENARIO_OPTION_CORE_AGENT_MISMATCH')
    by_id = {t['task_id']: t for t in tasks}

    def ancestors(task):
        pending = list(task.get('depends_on', []))
        seen = set()
        while pending:
            parent = pending.pop()
            if parent not in seen and parent in by_id:
                seen.add(parent)
                pending.extend(by_id[parent].get('depends_on', []))
        return seen

    for branch in CORE[tid]:
        own = [t for t in tasks if t.get('scenario_id') == branch.branch_id]
        matched = {}
        for step in branch.steps:
            if step.condition:
                continue
            unit = step.template_id
            if unit.endswith('_projection'):
                candidates = [t for t in own if t.get('agent') == 'fund']
            elif unit == 'policy_candidate_search':
                candidates = [t for t in own if 'policy' not in excluded and t.get('agent') == 'policy'
                              and (t.get('search_spec') or {}).get('mode') == 'recommendations']
            else:
                kind = unit.split('_', 1)[0]
                candidates = [t for t in own if 'product' not in excluded and t.get('agent') == 'product'
                              and (t.get('search_spec') or {}).get('mode') == 'recommendations'
                              and kind in ((t.get('search_spec') or {}).get('product_types') or [])]
            dependencies = [matched[d] for d in step.depends_on if d in matched]
            candidates = [t for t in candidates if all(ancestors(t) & required for required in dependencies)]
            if not candidates:
                raise ContractError('SCENARIO_REQUIRED_WORK_MISSING:' + branch.branch_id + ':' + unit)
            matched[step.task_id] = {t['task_id'] for t in candidates}


def attach_options(selection, decision):
    """Atomic deterministic augmentation; native plan validators stay final.

    No new State field. Stable task IDs are only generated by this server.
    Repeated calls with the exact same server tasks are idempotent.
    """
    options = selection.scenario_options
    if not options or decision.get('kind') != 'submit_plan':
        return decision
    if decision.get('selected_scenario_id') or decision.get('retry_task_ids'):
        raise ContractError('SCENARIO_OPTION_PROTECTED_PLAN')
    scenario = decision.get('scenario_state') or {}
    scenarios = scenario.get('scenarios') or []
    candidate = deepcopy(decision)
    tasks = candidate.get('execution_plan', {}).get('tasks')
    if not isinstance(tasks, list):
        raise ContractError('SCENARIO_OPTION_PLAN_REQUIRED')
    expected = _expected_tasks(options)
    if any(t['agent'] in {e['agent'] for e in selection.route.excluded_agents} for t in expected):
        raise ContractError('SCENARIO_OPTION_EXCLUDED_AGENT')
    by_id = {t['task_id']: t for t in expected}
    core = []
    seen = set()
    for task in tasks:
        if not isinstance(task, dict) or not isinstance(task.get('depends_on'), list):
            raise ContractError('SCENARIO_OPTION_INVALID_TASK')
        tid = task.get('task_id', '')
        if not isinstance(tid, str) or not tid or tid in seen:
            raise ContractError('SCENARIO_OPTION_DUPLICATE_TASK')
        seen.add(tid)
        if tid.startswith(PREFIX):
            if task != by_id.get(tid):
                raise ContractError('SCENARIO_OPTION_RESERVED_TASK_ID')
        else:
            if any(dep.startswith(PREFIX) for dep in task.get('depends_on', []) if isinstance(dep, str)):
                raise ContractError('SCENARIO_OPTION_CORE_DEPENDENCY_FORBIDDEN')
            core.append(task)
    excluded = {e['agent'] for e in selection.route.excluded_agents}
    _core_complete(selection.scenario_template, scenarios, core, excluded)
    merged = list(core)
    for extra in expected:
        if not any(_covers_facts(t, extra) for t in merged):
            merged.append(extra)
    candidate['execution_plan']['tasks'] = merged
    # Reuse actual native normalization, fanout and candidate/work budget checks.
    from agent.supervisor.engine.nodes.template_gate import _validated_plan
    _validated_plan(candidate)
    decision.clear()
    decision.update(candidate)
    return decision
