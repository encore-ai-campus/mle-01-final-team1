"""Server-owned scenario composition. Public intent IDs stay backward compatible.

Work units are smaller than public consultation templates: a new savings
recommendation must not be mistaken for a reported contract projection.
"""
from dataclasses import dataclass

from agent.supervisor.planning.scenarios.registry import draft_only, is_strategy, scenario_recipe


@dataclass(frozen=True)
class Work:
    template_id: str
    task_id: str
    depends_on: tuple[str, ...] = ()
    condition: str = ''


@dataclass(frozen=True)
class BranchWork:
    branch_id: str
    steps: tuple[Work, ...]


def _contract(*, policy=False, savings=False):
    steps = [Work('contract_terms_lookup', 'early_terms', condition='contract_name_known')]
    if policy:
        steps.append(Work('policy_candidate_search', 'replacement_policy'))
    else:
        steps.append(Work('deposit_candidate_search', 'replacement_deposit'))
        if savings:
            steps.append(Work('savings_candidate_search', 'replacement_saving'))
    steps.append(Work('contract_switch_projection', 'switch_projection', tuple(s.task_id for s in steps)))
    return (BranchWork('keep', (Work('contract_keep_projection', 'keep_projection'),)),
            BranchWork('switch', tuple(steps)))


def _pair(*, baseline='', alternative='', loan_terms=False):
    def branch(sid, search):
        steps = (Work(search, sid + '_search'),) if search else ()
        required_dependencies = tuple(s.task_id for s in steps)
        # Optional public reference is supplemental, not an actual signed loan
        # or a mandatory dependency. An unavailable lookup cannot block Fund.
        if loan_terms and sid == 'alternative':
            steps += (Work('contract_terms_lookup', sid + '_terms', condition='contract_name_known'),)
        return BranchWork(sid, steps + (Work('branch_financial_projection', sid + '_fund',
                                              required_dependencies),))
    return branch('baseline', baseline), branch('alternative', alternative)


# The nine existing native contract/cashflow recipes now use one composition path.
# Keep their exact task IDs, ordering and comparison semantics.
CORE = {
    'contract_switch': _contract(savings=True),
    'deposit_switch': _contract(),
    'policy_switch': _contract(policy=True),
    'loan_repayment': _pair(),
    'loan_refinance': _pair(alternative='loan_candidate_search', loan_terms=True),
    'debt_vs_savings': _pair(baseline='savings_candidate_search'),
    'liquidity_crisis': _pair(),
    'contract_maturity': _pair(alternative='deposit_candidate_search'),
    'budget_reallocation': _pair(),
}

# Optional public information does not feed the core financial comparison.
# Allow only named/look-up public work, or explicit supplemental policy search.
# No optional money calculation or recursively nested scenario is authorized.
_PRODUCT = ('product_lookup', 'product_facts_lookup', 'product_search')
_POLICY = ('policy_lookup', 'policy_facts_lookup')
OPTIONS = {
    'contract_switch': {'keep': _PRODUCT, 'switch': _PRODUCT + _POLICY + ('policy_search',)},
    'deposit_switch': {'keep': _PRODUCT, 'switch': _PRODUCT + _POLICY + ('policy_search',)},
    'policy_switch': {'keep': _PRODUCT, 'switch': _PRODUCT + _POLICY},
    'loan_repayment': {'baseline': _PRODUCT, 'alternative': _PRODUCT},
    'loan_refinance': {'baseline': _PRODUCT, 'alternative': _PRODUCT},
    'debt_vs_savings': {'baseline': _PRODUCT + _POLICY + ('policy_search',), 'alternative': _PRODUCT},
    'liquidity_crisis': {'baseline': (), 'alternative': _PRODUCT},
    'contract_maturity': {'baseline': (), 'alternative': _PRODUCT},
    'budget_reallocation': {'baseline': _PRODUCT, 'alternative': _PRODUCT + _POLICY + ('policy_search',)},
}
# Reserved for the server: a plan that carries this ID without being the
# materialized option is rejected before publication (scenario_options).
OPTION_PREFIX = 'scenario_extra_'


def optional_task_ids(plan):
    """Supplementary public lookups that no calculation of the plan depends on."""
    tasks = (plan or {}).get('tasks') or []
    used = {dep for task in tasks for dep in task.get('depends_on') or []}
    return {task['task_id'] for task in tasks
            if task['task_id'].startswith(OPTION_PREFIX) and task.get('agent') in ('product', 'policy')
            and not task.get('depends_on') and task['task_id'] not in used}


from agent.supervisor.planning.scoped_execution import STRATEGIES as _SCOPED_STRATEGIES
for _tid in _SCOPED_STRATEGIES:
    CORE[_tid] = tuple(BranchWork(b.id, (Work('branch_financial_projection', b.id + '_projection'),))
                       for b in scenario_recipe(_tid).branches)
    OPTIONS[_tid] = {b.id: _PRODUCT + _POLICY + ('policy_search',) for b in scenario_recipe(_tid).branches}

def validate_registry():
    if set(OPTIONS) != set(CORE):
        raise ValueError('SCENARIO_OPTION_REGISTRY_MISMATCH')
    for tid, branches in CORE.items():
        if not is_strategy(tid) or draft_only(tid):
            raise ValueError('INVALID_CORE_SCENARIO')
        ids = tuple(b.id for b in scenario_recipe(tid).branches)
        if tuple(b.branch_id for b in branches) != ids or set(OPTIONS[tid]) != set(ids):
            raise ValueError('SCENARIO_BRANCH_REGISTRY_MISMATCH')
        all_ids = set()
        for branch in branches:
            earlier = set()
            if not any(not s.condition for s in branch.steps):
                raise ValueError('EMPTY_REQUIRED_BRANCH')
            for step in branch.steps:
                if step.task_id in all_ids or not set(step.depends_on) <= earlier:
                    raise ValueError('INVALID_SCENARIO_WORK_DAG')
                if step.condition not in ('', 'contract_name_known'):
                    raise ValueError('UNKNOWN_SCENARIO_WORK_CONDITION')
                earlier.add(step.task_id)
                all_ids.add(step.task_id)
            if any(is_strategy(t) for t in OPTIONS[tid][branch.branch_id]):
                raise ValueError('NESTED_SCENARIO_NOT_ALLOWED')


def options_view(catalog):
    """Compact decision prompt; derived from the same server allowlist."""
    return {tid: {sid: [t for t in options if t in catalog]
                  for sid, options in branches.items() if any(t in catalog for t in options)}
            for tid, branches in OPTIONS.items() if tid in catalog}


def composition_view(tid):
    """Diagnostics only; never new TaskDraft or MainState fields."""
    if tid not in CORE:
        return None
    return {branch.branch_id: {
        'required': [s.template_id for s in branch.steps if not s.condition],
        'conditional': [{'template_id': s.template_id, 'condition': s.condition}
                        for s in branch.steps if s.condition],
        'selectable': list(OPTIONS[tid][branch.branch_id]),
    } for branch in CORE[tid]}


def compile_core(builder, tid, *, contract_name, emit):
    """Execute a registered composition into the existing Builder, in DAG order.

    Conditional absent work never leaves a dangling dependency. The emitter
    owns domain-specific inputs; the registry owns branch placement and order.
    """
    branches = CORE[tid]
    builder.require_branches(*(b.branch_id for b in branches))
    manifest = {}
    for branch in branches:
        emitted = set()
        manifest[branch.branch_id] = []
        for step in branch.steps:
            if step.condition == 'contract_name_known' and not contract_name:
                continue
            deps = tuple(dep for dep in step.depends_on if dep in emitted)
            task_id = emit(step, branch.branch_id, deps)
            if task_id != step.task_id:
                raise ValueError('SCENARIO_WORK_NOT_EMITTED')
            emitted.add(task_id)
            manifest[branch.branch_id].append({'template_id': step.template_id, 'task_id': task_id,
                                                'kind': 'conditional' if step.condition else 'required'})
    builder.extra['scenario_composition'] = composition_view(tid)
    builder.extra['branch_work_manifest'] = manifest


validate_registry()
