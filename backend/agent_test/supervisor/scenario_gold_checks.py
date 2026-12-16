"""Read-only v3 oracle grading. This module never creates runtime inputs or calls a model."""
from __future__ import annotations

import json
from collections import Counter
from ..common.metrics import check, na, matches_any
from .observations import applied_templates, decision_status, historic_failures

# Production registry is consulted by the adapter, not derived from expected answers.
# The explicit set is passed in as an observation for offline replay, too.


def selection_keys(route):
    if not isinstance(route, dict) or not isinstance(route.get('selections'), (list, tuple)):
        return None
    out = []
    for row in route['selections']:
        if not isinstance(row, dict) or not isinstance(row.get('template_id'), str):
            return None
        branch = row.get('scenario_branch') or ''
        if not isinstance(branch, str):
            return None
        out.append(row['template_id'] + ('@' + branch if branch else ''))
    return out


def _match(actual, alternatives):
    return any(Counter(actual) == Counter(a) for a in alternatives)


def _check(rows, name, group, ok, expected=None, actual=None, *, note=None, critical=True):
    rows.append(check(name, group, ok, expected=expected, actual=actual, note=note, critical=critical))


def _review(rows, name, group, note):
    _check(rows, name, group, None, note=note)


def _pairs(rows):
    if not isinstance(rows, list):
        return None
    if any(not isinstance(x, dict) or not isinstance(x.get('scope'), str) or not isinstance(x.get('field'), str) for x in rows):
        return None
    return {(x['scope'], x['field']) for x in rows}


def _pair_view(values):
    return sorted([{'scope': scope, 'field': field} for scope, field in values], key=lambda x: (x['scope'], x['field']))


def _tasks(patch):
    plan = patch.get('execution_plan')
    if not isinstance(plan, dict) or not isinstance(plan.get('tasks'), list):
        return None
    if any(not isinstance(t, dict) for t in plan['tasks']):
        return None
    return plan['tasks']


def _branch_ids(patch):
    state = patch.get('scenario_state')
    if state is None:
        return []
    if not isinstance(state, dict) or not isinstance(state.get('scenarios'), list):
        return None
    rows = state['scenarios']
    if any(not isinstance(r, dict) or not isinstance(r.get('id'), str) for r in rows):
        return None
    return [r['id'] for r in rows]


def _role(task, role):
    agent, _, kind = role.partition(':')
    if task.get('agent') != agent:
        return False
    if not kind:
        return True
    spec = task.get('search_spec') or {}
    if kind in {'facts', 'recommendations'}:
        return spec.get('mode') == kind
    return spec.get('mode') == 'recommendations' and kind in (spec.get('product_types') or [])


def _option_match(task, option):
    template = option['template_id']
    agent = 'policy' if template.startswith('policy_') else 'product'
    spec = task.get('search_spec') or {}
    if task.get('agent') != agent or task.get('scenario_id') != option['branch_id'] or task.get('depends_on') or task.get('candidate_source_task_id'):
        return False
    if template == 'policy_search':
        return spec.get('mode') == 'recommendations' and not spec.get('targets')
    if spec.get('mode') != 'facts':
        return False
    if option.get('target') and not any(t.get('name') == option['target'] for t in spec.get('targets', []) if isinstance(t, dict)):
        return False
    return set(option.get('fact_fields', [])) <= set(spec.get('fact_fields') or [])


def _requirements(expected, actual, rows, metrics):
    oracle = expected.get('requirements_oracle')
    if oracle is None:
        return
    composed = actual.get('composed_requests') or []
    request = (composed[-1].get('request') if composed and isinstance(composed[-1], dict) else None)
    if not isinstance(request, dict):
        # An absent composer on a fast/native path does not prove empty requirements.
        _review(rows, 'oracle.requirements', 'requirements', 'Requirement contract not observed; do not infer it from gold or from no port calls')
        return
    actual_pairs = {k: _pairs(request.get(k + '_information')) for k in ('required', 'optional', 'conditional')}
    if any(v is None for v in actual_pairs.values()):
        _check(rows, 'oracle.requirements', 'requirements', False, note='Malformed/missing required contract fields')
        return
    alternatives = []
    for alt in oracle['alternatives']:
        gold = {k: _pairs(alt[k]) for k in actual_pairs}
        diffs = {k: {'missing': _pair_view(gold[k] - actual_pairs[k]), 'unexpected': _pair_view(actual_pairs[k] - gold[k])} for k in actual_pairs}
        # Required=False: the gold provides a minimum, not permission to ask arbitrary questions.
        required_ok = not diffs['required']['missing'] and (not oracle['strict_required'] or not diffs['required']['unexpected'])
        # Optional scope may be a valid superset; record mismatch for review rather than invent policy.
        optional_ok = not diffs['optional']['missing'] and not diffs['optional']['unexpected']
        conditional_ok = not diffs['conditional']['missing'] and not diffs['conditional']['unexpected']
        alternatives.append((required_ok, optional_ok, conditional_ok, diffs))
    best = min(alternatives, key=lambda a: (not a[0], not a[2], not a[1], sum(len(v) for d in a[3].values() for v in d.values())))
    _check(rows, 'oracle.required_information', 'requirements', best[0], oracle, best[3]['required'])
    # Do not silently approve unresolved policy differences, or allow optional fields to block work.
    _check(rows, 'oracle.optional_information', 'requirements', True if best[1] else None, actual=best[3]['optional'], note=None if best[1] else 'Optional scope differs; needs gold/policy review', critical=False)
    _check(rows, 'oracle.conditional_information', 'requirements', best[2], actual=best[3]['conditional'])
    metrics['oracle_required_match'] = float(best[0])
    metrics['oracle_conditional_match'] = float(best[2])
    metrics['oracle_optional_exact_match'] = float(best[1])


def _plan(expected, actual, rows, metrics):
    oracle = expected.get('plan_oracle')
    if oracle is None:
        return
    patch = actual.get('state_patch')
    route = actual.get('next_node')
    if not isinstance(patch, dict) or not isinstance(route, str):
        _review(rows, 'oracle.publish_policy', 'plan', 'No final State delta / route observed')
        return
    policy = oracle['publish_policy']
    published = route == 'plan_validator'
    tasks = _tasks(patch)
    sids = _branch_ids(patch)
    if not published:
        has_work = bool(tasks) or 'execution_plan' in patch and patch['execution_plan'] is not None
        ok = not has_work and route in expected.get('routes', [])
        _check(rows, 'oracle.publish_policy', 'plan', ok, policy, {'route': route, 'has_work': has_work})
        if policy == 'native_validated' and route not in {'ask_user'}:
            _check(rows, 'oracle.required_branch_roles', 'plan', False, note='Required scenario plan was not published or validly deferred')
        elif route == 'ask_user' and ok:
            pending = [p for p in patch.get('pending_input', []) if p.get('status') == 'pending']
            valid_wait = bool(pending) and all(p.get('fields') and p.get('question') for p in pending) and patch.get('phase') == 'waiting_for_user'
            _check(rows, 'oracle.valid_wait', 'plan', valid_wait, actual=pending)
            if valid_wait:
                rows.append(na('oracle.published_branch_layout', 'plan', 'No plan published: legitimate waiting route shape; separate question checks still apply'))
        if policy == 'no_unapproved_options' and not has_work:
            _check(rows, 'oracle.no_unapproved_options', 'plan', True)
        return
    if tasks is None or not tasks or sids is None:
        _check(rows, 'oracle.publish_policy', 'plan', False, policy, note='Published route lacks a valid observed plan')
        return
    if policy == 'no_plan':
        _check(rows, 'oracle.publish_policy', 'plan', False, policy, route)
    elif policy in {'single', 'guidance_only'}:
        _check(rows, 'oracle.publish_policy', 'plan', len(sids) <= 1 and len({t.get('scenario_id') for t in tasks if t.get('scenario_id')}) <= 1, policy, sids)
    elif policy == 'native_validated':
        ok = Counter(sids) == Counter(oracle['branch_ids'])
        _check(rows, 'oracle.published_branch_layout', 'plan', ok, oracle['branch_ids'], sids)
        metrics['oracle_branch_exact_match'] = float(ok)
        missing = {b: [role for role in roles if not any(_role(t, role) for t in tasks if t.get('scenario_id') == b)] for b, roles in oracle['required_branch_roles'].items()}
        _check(rows, 'oracle.required_branch_roles', 'plan', not any(missing.values()), oracle['required_branch_roles'], missing)
        # Conditional roles require independent trigger evidence, not a blanket presence check.
        if oracle.get('conditional_branch_roles'):
            found = {b: [role for role in roles if any(_role(t, role) for t in tasks if t.get('scenario_id') == b)] for b, roles in oracle['conditional_branch_roles'].items()}
            _review(rows, 'oracle.conditional_branch_roles', 'plan', 'Conditional trigger not fully observed; actual roles: ' + json.dumps(found, ensure_ascii=False))
    elif policy == 'no_unapproved_options':
        reserved = [t.get('task_id') for t in tasks if str(t.get('task_id', '')).startswith('scenario_extra_')]
        _check(rows, 'oracle.no_unapproved_options', 'plan', False if reserved else None, actual=reserved, note='Non-reserved unapproved work must also be independently verified')
    else:
        _review(rows, 'oracle.publish_policy', 'plan', 'Unsupported publish policy')
    if oracle.get('forbid_cross_branch_dependencies'):
        by_id = {t.get('task_id'): t for t in tasks}
        bad = [(t.get('task_id'), d) for t in tasks for d in t.get('depends_on', []) if d not in by_id or by_id[d].get('scenario_id') not in (None, t.get('scenario_id'))]
        _check(rows, 'oracle.cross_branch_dependencies', 'plan', not bad, actual=bad)
    if oracle.get('options') is not None:
        expected_options = oracle['options']
        missing = [o for o in expected_options if not any(_option_match(t, o) for t in tasks)]
        unexpected = [t.get('task_id') for t in tasks if str(t.get('task_id', '')).startswith('scenario_extra_') and not any(_option_match(t, o) for o in expected_options)]
        extra_ids = {t.get('task_id') for t in tasks if str(t.get('task_id', '')).startswith('scenario_extra_')}
        dependent = [t.get('task_id') for t in tasks if set(t.get('depends_on', [])) & extra_ids or t.get('candidate_source_task_id') in extra_ids]
        _check(rows, 'oracle.published_options', 'plan', not missing and not unexpected and not dependent, expected_options, {'missing': missing, 'unexpected': unexpected, 'dependent': dependent})
        metrics['oracle_options_match'] = float(not missing and not unexpected and not dependent)
    for item in oracle.get('fund_evidence', []):
        body = json.dumps([t for t in tasks if t.get('agent') == 'fund' and t.get('scenario_id') == item['branch_id']], ensure_ascii=False)
        own_groups = {tuple(p) for p in item['patterns']}
        foreign = [p for other in oracle['fund_evidence'] if other['branch_id'] != item['branch_id'] for p in other['patterns'] if tuple(p) not in own_groups]
        mixed = [p for p in foreign if matches_any(body, p)]
        ok = all(matches_any(body, p) for p in item['patterns']) and not mixed
        _check(rows, 'oracle.fund_evidence:' + item['branch_id'], 'plan', ok, item['patterns'], {'branch_tasks': body, 'other_branch_patterns_found': mixed})



def _partial_scope(expected, actual, rows):
    oracle = (expected.get('plan_oracle') or {}).get('partial_scope')
    if not oracle:
        return
    selected = actual.get('composed_requests') or []
    latest = selected[-1] if selected else {}
    scope = 'template:' + oracle['template_id']
    field = oracle['field']
    resolved = latest.get('resolved_information')
    missing = latest.get('missing_information')
    if isinstance(resolved, list) and isinstance(missing, list):
        bad = [r for r in resolved if r.get('scope') == scope and r.get('field') == field]
        gap = [r for r in missing if r.get('scope') == scope and r.get('field') == field]
        _check(rows, 'oracle.partial_scope', 'requirements', not bad and bool(gap), oracle, {'resolved_target': bad, 'missing_target': gap})
    else:
        _review(rows, 'oracle.partial_scope', 'requirements', 'Scoped fact provenance not observed; a flat field name is insufficient')

def _pending(expected, actual, rows):
    patch = actual.get('state_patch')
    if not isinstance(patch, dict):
        return
    if not any(k in expected for k in ('required_question_fields', 'forbidden_question_fields')):
        return
    pending = [p for p in patch.get('pending_input', []) if p.get('status') == 'pending']
    fields = {f for p in pending for f in p.get('fields', []) if isinstance(f, str)}
    required = set(expected.get('required_question_fields', []))
    forbidden = set(expected.get('forbidden_question_fields', []))
    _check(rows, 'oracle.pending_input', 'requirements', required <= fields and not fields & forbidden and (not required or fields <= required | set(expected.get('allowed_question_fields', []))), {'required': sorted(required), 'forbidden': sorted(forbidden)}, sorted(fields))


def grade(expected, actual, *, strategy_ids):
    """Return new checks + metrics without changing existing golden data."""
    rows, metrics = [], {}
    if not isinstance(actual, dict):
        _review(rows, 'oracle.observation', 'decision', 'No execution observation available')
        return rows, metrics
    oracle = expected.get('decision_oracle')
    if oracle is not None:
        decisions = actual.get('decisions') or []
        attempts = actual.get('decision_attempts') or []
        status = decision_status(actual)
        failures = historic_failures(actual)
        if status in {'response', 'response_with_selection_error', 'initial_error_then_response', 'contract_error', 'selection_error'}:
            metrics['decision_contract_error'] = float(status == 'contract_error' or any(x.get('error_type') in {'ContractError', 'SupervisorContractError'} for x in attempts + failures))
        if decisions:
            first = decisions[0]
            keys = selection_keys(first)
            strategies = [s['template_id'] for s in first.get('selections', []) if isinstance(s, dict) and s.get('template_id') in strategy_ids] if isinstance(first, dict) and isinstance(first.get('selections'), (list, tuple)) else []
            if not isinstance(first, dict):
                first = {}
            scenario = strategies[0] if len(strategies) == 1 else 'PASS' if not strategies and first.get('kind') == 'template' else None
            if len(strategies) > 1:
                scenario = 'multiple_strategies'
            ok = keys is not None and _match(keys, oracle['selection_sets']) and first.get('kind') in oracle['routes'] and scenario == oracle['scenario']
            _check(rows, 'oracle.initial_decision', 'decision', ok, oracle, {'route': first.get('kind'), 'scenario': scenario, 'selection_keys': keys})
            metrics['decision_observed_exact_match'] = float(ok)
            metrics['decision_attempt_exact_match'] = float(ok and (not attempts or attempts[0].get('status') == 'returned'))
        elif status in {'contract_error', 'selection_error'}:
            _check(rows, 'oracle.decision_contract', 'decision', False, note='Decision/selection error; raw classification correctness unmeasured', actual=attempts or failures)
            metrics['decision_attempt_exact_match'] = 0.0
        elif status == 'not_called':
            rows.append(na('oracle.initial_decision', 'decision', 'Confirmed no Decision call; fast/native path is not model accuracy'))
        else:
            _review(rows, 'oracle.initial_decision', 'decision', 'Decision call or return observation unavailable')
        if failures and decisions:
            _check(rows, 'oracle.selection_contract', 'decision', False, actual=failures)
        selected = actual.get('composed_requests') or []
        effective = actual.get('effective_template')
        if 'template_sets' in expected:
            # Composer is a proposal, not a published selection. A single actual template
            # must match; multi-selection only with recorded final application evidence.
            final_ids = actual.get('applied_template_ids')
            if final_ids is None and effective:
                final_ids = applied_templates(selected, effective, actual.get('state_patch') or {}, actual.get('next_node'), actual.get('trace') or [])
            if final_ids is None:
                if actual.get('next_node') == 'ask_user' and selected and effective and effective == selected[-1].get('scenario_template'):
                    rows.append(na('oracle.applied_templates', 'decision', 'Scenario selected; option publication deferred until a plan exists'))
                else:
                    _review(rows, 'oracle.applied_templates', 'decision', 'Final applied template set not observed (composer alone is not proof)')
            else:
                ok = _match(final_ids, expected['template_sets'])
                _check(rows, 'oracle.applied_templates', 'decision', ok, expected['template_sets'], final_ids)
                metrics['applied_template_exact_match'] = float(ok)
            if selected and selected[-1].get('route') is not None:
                scoped_keys = selection_keys(selected[-1]['route'])
                _check(rows, 'oracle.composed_selection', 'decision', scoped_keys is not None and _match(scoped_keys, oracle['selection_sets']), oracle['selection_sets'], scoped_keys)
    _requirements(expected, actual, rows, metrics)
    _partial_scope(expected, actual, rows)
    _pending(expected, actual, rows)
    _plan(expected, actual, rows, metrics)
    return rows, metrics


# Old native checks measure independent routing, ownership, DAG and limits.
# The Oracle replaces overlapping template/requirements/branch checks in v3.
_INDEPENDENT = {'route', 'route_contract', 'input_unchanged', 'profile_read_only',
                'approval_boundary', 'hypothetical_no_save', 'dag_and_intent_contract',
                'candidate_budget', 'required_agents', 'allowed_agents', 'clarification_contract',
                'no_new_work_while_waiting', 'no_new_work_on_compose', 'memory_request_presence',
                'max_memory_calls', 'max_profile_calls', 'max_decision_calls', 'max_planner_calls'}


def legacy_independent_checks(checks):
    return [c for c in checks if c.get('name') in _INDEPENDENT or str(c.get('name', '')).startswith(('task_chain_', 'dependency_'))]
