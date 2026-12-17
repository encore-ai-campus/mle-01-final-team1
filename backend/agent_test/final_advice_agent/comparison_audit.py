"""Independent comparison audit of fixed accepted input and delivered Advice.

No Fund calculation, Supervisor execution, network, or model is invoked.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from ..common.metrics import check, na

# These are evaluation invariants of the documented new comparison contracts,
# intentionally independent of the production _RULES / assess_metrics tables.
RULES = {
    'calculate_scoped_housing_cost': ('horizon_months', ('available_cash_krw',), {
        'housing_total_cost_krw', 'monthly_housing_cost_krw', 'locked_own_deposit_krw', 'remaining_loan_principal_krw'}),
    'calculate_scoped_reallocation': ('horizon_months', ('available_cash_krw', 'monthly_free_budget_krw',
        'a_keep_value_krw', 'a_net_refund_krw', 'a_monthly_due_krw', 'b_keep_value_krw', 'b_net_refund_krw', 'b_monthly_due_krw'), {
        'comparison_assets_krw', 'remaining_cash_krw', 'retained_contract_value_krw', 'monthly_required_krw'}),
    'calculate_scoped_goal_debt': ('horizon_months', ('target_amount_krw', 'initial_goal_assets_krw', 'monthly_free_budget_krw',
        'loan_balance_krw', 'loan_annual_rate_pct', 'loan_term_months', 'loan_repayment_method', 'extra_repayment_fee_krw', 'extra_repayment_permission'), {
        'projected_goal_amount_krw', 'funding_gap_krw', 'remaining_debt_krw', 'net_position_krw', 'total_interest_krw', 'total_prepayment_fees_krw'}),
    'calculate_savings_maturity': ('term_months', ('monthly_contribution_krw', 'contribution_timing'), {
        'gross_maturity_krw', 'net_maturity_krw', 'gross_interest_krw', 'net_interest_krw'}),
    'calculate_deposit_maturity': ('term_months', ('principal_krw',), {
        'gross_maturity_krw', 'net_maturity_krw', 'gross_interest_krw', 'net_interest_krw'}),
}
CONVENTIONS = ('interest_type', 'compounding', 'compounding_period', 'compounds_per_year', 'tax_rate_pct')
HIGHER = frozenset({'projected_net_worth_krw', 'projected_total_assets_krw', 'ending_cash_krw', 'gross_maturity_krw',
                    'net_maturity_krw', 'gross_interest_krw', 'net_interest_krw', 'total_product_interest_krw',
                    'projected_goal_amount_krw', 'achievement_pct', 'total_cash_support_krw', 'total_expense_offset_krw',
                    'comparison_assets_krw', 'net_position_krw'})
LOWER = frozenset({'projected_total_debt_krw', 'total_loan_interest_krw', 'funding_gap_krw', 'required_monthly_contribution_krw',
                    'housing_total_cost_krw', 'monthly_housing_cost_krw', 'remaining_loan_principal_krw', 'remaining_debt_krw',
                    'total_interest_krw', 'total_prepayment_fees_krw'})


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    try:
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except InvalidOperation:
        return None


def _base(value):
    n = _number(value)
    return n if n is not None else value if isinstance(value, str) else None


def _original(state, payload):
    source = (state.get('agent_results') or {}).get(payload.get('source_task_id')) or {}
    if source.get('run_id') != payload.get('source_run_id'):
        return None, {}
    evidence = ((source.get('data') or {}).get('calculation_evidence') or {}).get(payload.get('evidence_ref')) or {}
    inputs = evidence.get('inputs')
    return evidence.get('tool'), inputs if isinstance(inputs, dict) else {}


def _compatible(tool, name, group, horizons, state):
    period, common, allowed = RULES[tool]
    if name not in allowed or not horizons or any(type(h) is not int or h <= 0 for h in horizons) or len(set(horizons)) != 1:
        return False
    if any(p.get('value_kind') != 'assumed' or not isinstance(p.get('as_of'), str) or not p['as_of']
           or p.get('feasible') is False or _number(p.get('value')) is None for p in group):
        return False
    for field in ('name', 'unit', 'value_kind', 'amount_basis', 'as_of'):
        if any(p.get(field) != group[0].get(field) for p in group):
            return False
    if tool == 'calculate_scoped_reallocation' and any(p.get('feasible') is not True for p in group):
        return False
    originals = [_original(state, p) for p in group]
    if any(t != tool for t, _ in originals):
        return False
    inputs = [i for _, i in originals]
    if any(_number(i.get(period)) != Decimal(horizons[0]) for i in inputs):
        return False
    for field in common:
        values = [_base(i.get(field)) for i in inputs]
        if any(v is None or v != values[0] for v in values):
            return False
    if tool in ('calculate_savings_maturity', 'calculate_deposit_maturity'):
        for field in CONVENTIONS:
            if any(field in i for i in inputs) and not all(field in i and i[field] == inputs[0].get(field) for i in inputs):
                return False
    return True


def conditional_partial_allowed(state, resolved, synthesis, comparison):
    """Independently recognize the narrow existing termination-terms exception.

    An arbitrary missing task, a partial Fund calculation, or a warning alone
    cannot authorize comparison. This does not permit any metric leader.
    """
    if (synthesis.get('native_contract') != 'validated' or not comparison
            or comparison.get('kind') != 'scenario' or comparison.get('status') != 'comparable_metrics'
            or not comparison.get('rows') or getattr(resolved, 'blocked', {}) or getattr(resolved, 'omissions', [])):
        return False
    branches = (getattr(resolved, 'advice_hierarchy', None) or {}).get('branches', [])
    if any(any(b.get(k) for k in ('blocked', 'omissions', 'unaccepted_task_ids', 'missing_task_ids', 'unusable_task_ids')) for b in branches):
        return False
    gaps = [o for o in getattr(resolved, 'outcomes', []) if o.get('outcome') != 'found']
    if not gaps:
        return False
    tasks = {t['task_id']: t for t in (state.get('execution_plan') or {}).get('tasks', [])}
    accepted = getattr(resolved, 'accepted', {})
    gap_ids = set()
    for observation in gaps:
        tid = observation.get('source_task_id')
        task = tasks.get(tid, {})
        spec = task.get('search_spec') or {}
        out = accepted.get(tid, {})
        data = out.get('data') or {}
        meta = data.get('search_meta') or {}
        warnings = out.get('warnings')
        targets = spec.get('targets') or []
        outcome = observation.get('outcome')
        if not (task.get('agent') == observation.get('agent') == 'product'
                and spec.get('mode') == observation.get('mode') == data.get('mode') == 'facts'
                and 'early_termination_terms' in (spec.get('fact_fields') or [])
                and targets and all(t.get('kind') in {'product_name', 'product_id'} for t in targets)
                and outcome in {'no_match', 'partial'} and meta.get('outcome') == outcome
                and out.get('status') == 'completed' and data.get('facts') == data.get('candidates') == []
                and out.get('evidence_refs') == out.get('needed_fields') == []
                and all(type(meta.get(k)) is int and meta[k] == 0 for k in ('candidate_limit', 'retrieved_count',
                    'reviewed_count', 'selected_count', 'unknown_filter_count', 'excluded_count', 'fact_count'))
                and isinstance(warnings, list) and all(w == 'FACTS_INCOMPLETE_OR_AMBIGUOUS' for w in warnings)
                and (outcome == 'no_match' or 'FACTS_INCOMPLETE_OR_AMBIGUOUS' in warnings)):
            return False
        gap_ids.add(tid)
    from agent.consultation.scope import SWITCH_WARNING

    def ancestors(tid):
        seen, pending = set(), list(tasks.get(tid, {}).get('depends_on', []))
        while pending:
            dep = pending.pop()
            if dep not in seen:
                seen.add(dep)
                pending.extend(tasks.get(dep, {}).get('depends_on', []))
        return seen

    covered = set()
    for row in comparison['rows']:
        if row.get('tool') != 'calculate_strategy_assets':
            return False
        for cell in row.get('cells', []):
            metric = cell.get('metric') or {}
            tid = metric.get('source_task_id')
            if SWITCH_WARNING in accepted.get(tid, {}).get('warnings', []):
                covered.update(gap_ids & ancestors(tid))
    return covered == gap_ids


def audit_comparison(state, resolved, comparison, synthesis, checks, metrics):
    if not isinstance(comparison, dict) or comparison.get('kind') != 'scenario':
        checks.append(na('comparison.independent_basis', 'synthesis', 'No scenario metric table'))
        return {'applicable': False}
    scenarios = getattr(resolved, 'scenarios', [])
    ids = [s['id'] for s in scenarios]
    horizons = [s.get('horizon_months') for s in scenarios]
    rows = comparison.get('rows') or []
    partial = synthesis.get('coverage') == 'partial'
    conditional = partial and conditional_partial_allowed(state, resolved, synthesis, comparison)
    inventory = defaultdict(lambda: defaultdict(list))
    for ref, item in resolved.items.items():
        if item.get('kind') != 'M':
            continue
        p = item['payload']
        tool, _ = _original(state, p)
        if tool in RULES and p.get('name') in RULES[tool][2] and p.get('scenario_id') in ids:
            inventory[(tool, p['name'])][p['scenario_id']].append(p)
    required = set()
    if not partial and not getattr(resolved, 'blocked', {}) and not getattr(resolved, 'omissions', []):
        for (tool, name), by_branch in inventory.items():
            if ids and all(len(by_branch[sid]) == 1 for sid in ids):
                group = [by_branch[sid][0] for sid in ids]
                if _compatible(tool, name, group, horizons, state):
                    required.add((tool, name))
    actual = [(r.get('tool'), r.get('name')) for r in rows]
    errors = []
    if len(actual) != len(set(actual)):
        errors.append('duplicate_metric_rows')
    if (comparison.get('status') == 'comparable_metrics') != bool(rows):
        errors.append('comparison_status_mismatch')
    if partial and not conditional and rows:
        errors.append('unapproved_partial_comparison')
    observed_new = {k for k in actual if k[0] in RULES}
    if observed_new != required:
        errors.append({'missing_compatible_rows': sorted(required - observed_new), 'unexpected_rows': sorted(observed_new - required)})
    expected_leaders = []
    for row in rows:
        cells = row.get('cells') or []
        if [c.get('scenario_id') for c in cells] != ids or not ids:
            errors.append({'row': row.get('name'), 'reason': 'branch_inventory'})
            continue
        group = [c.get('metric') or {} for c in cells]
        name, tool = row.get('name'), row.get('tool')
        refs = []
        for sid, p in zip(ids, group):
            matched = [k for k, it in resolved.items.items() if it.get('kind') == 'M' and it['payload'] == p]
            if (len(matched) != 1 or p.get('scenario_id') != sid or p.get('name') != name
                    or _original(state, p)[0] != tool or any(p.get(k) != row.get(k) for k in ('unit', 'as_of', 'amount_basis', 'value_kind'))):
                errors.append({'row': name, 'reason': 'unverified_cell', 'branch': sid})
            refs.append(matched[0] if len(matched) == 1 else None)
        vals = [_number(p.get('value')) for p in group]
        if any(v is None for v in vals):
            errors.append({'row': name, 'reason': 'invalid_value'})
            continue
        if tool in RULES and not _compatible(tool, name, group, horizons, state):
            errors.append({'row': name, 'reason': 'incompatible_basis'})
        differences = row.get('differences') or []
        if len(differences) != len(ids) - 1:
            errors.append({'row': name, 'reason': 'difference_count'})
        else:
            for i, d in enumerate(differences, 1):
                if (d.get('from_scenario_id') != ids[0] or d.get('to_scenario_id') != ids[i]
                        or _number(d.get('value')) != vals[i] - vals[0]
                        or d.get('unit') != ('percentage_point' if row.get('unit') == '%' else row.get('unit'))
                        or d.get('source_metrics') != [group[0], group[i]]):
                    errors.append({'row': name, 'reason': 'invalid_difference', 'branch': ids[i]})
        direction = 'higher' if name in HIGHER else 'lower' if name in LOWER else None
        if direction and not partial and all(refs):
            best = (max if direction == 'higher' else min)(vals)
            expected_leaders.append({'metric': name, 'unit': row.get('unit'), 'direction': direction,
                'scenario_refs': [{'scenario_id': sid, 'ref': ref} for sid, ref in zip(ids, refs)],
                'leading_scenario_ids': [sid for sid, val in zip(ids, vals) if val == best],
                'tied': vals.count(best) > 1, 'scope': 'metric_only'})
    leaders = synthesis.get('metric_assessments') or []
    leader_ok = leaders == expected_leaders and synthesis.get('ranking_authorized') is False
    checks.append(check('comparison.independent_basis', 'synthesis', not errors, actual=errors, critical=True))
    checks.append(check('comparison.metric_only_leaders', 'synthesis', leader_ok,
                        expected=expected_leaders, actual=leaders, critical=True))
    metrics['comparison_basis_integrity'] = float(not errors)
    metrics['metric_assessment_integrity'] = float(leader_ok)
    return {'applicable': True, 'conditional_partial': conditional, 'errors': errors, 'leader_ok': leader_ok}
