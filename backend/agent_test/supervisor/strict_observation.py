"""Decision API and runtime template identity only; no plan, task or instruction grading."""
from collections import Counter
from copy import deepcopy

from ..common.diagnostics import error_details
from ..common.metrics import check, na
from .reuse_evaluation import primary_alternatives, reuse_expectations


class OfflineSelector:
    model = 'offline_no_decision'
    attempts = 0
    usage = ()

    def __init__(self):
        self.calls = 0

    def __call__(self, *args, **kwargs):
        from ..common.options import NeedsLive
        self.calls += 1
        raise NeedsLive('Actual Decision is required; use live mode')


def _selection_keys(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get('selections'), (list, tuple)):
        return None
    keys = []
    for row in raw['selections']:
        if not isinstance(row, dict) or not isinstance(row.get('template_id'), str):
            return None
        branch = row.get('scenario_branch') or ''
        if not isinstance(branch, str):
            return None
        keys.append(row['template_id'] + ('@' + branch if branch else ''))
    return keys


def _response_view(raw):
    if not isinstance(raw, dict):
        return {'invalid_type': type(raw).__name__}
    rows = raw.get('selections')
    return {'route': raw.get('route'), 'selections': [
        {k: deepcopy(row[k]) for k in ('template_id', 'scenario_branch') if k in row}
        if isinstance(row, dict) else None for row in rows] if isinstance(rows, list) else None}


class SelectorObserver:
    """Observe actual model attempts, including provider failures; preserve selector attributes."""

    def __init__(self, selector, invoke, stages, emit=None):
        self._selector = selector
        self._invoke = invoke
        request = getattr(selector, '_request', None)
        if callable(request):
            def observed(data, instructions, response_schema, name):
                row = {'name': name, 'status': 'started', 'api_attempted': None}
                stages.append(row)
                before = getattr(selector, 'attempts', None)
                try:
                    raw = request(data, instructions, response_schema, name)
                    row.update(status='returned', response=_response_view(raw))
                    # Slot presence only, not the user's product name, values or quotes.
                    if isinstance(raw, dict) and isinstance(raw.get('selections'), list):
                        row['slot_presence'] = [{'template_id': s.get('template_id') if isinstance(s.get('template_id'), str) else None,
                            'targets': len(s['info']['targets']) if isinstance(s['info'].get('targets'), list) else None,
                            'institution': bool((s.get('info') or {}).get('institution_name')),
                            'product_types': bool((s.get('info') or {}).get('product_types')),
                            'aspects': bool((s.get('info') or {}).get('aspects'))}
                            for s in raw['selections'] if isinstance(s, dict) and isinstance(s.get('info'), dict)]
                    return raw
                except Exception as exc:
                    row.update(status='error', **error_details(exc))
                    raise
                finally:
                    after = getattr(selector, 'attempts', None)
                    if type(after) is int and type(before) is int:
                        row['api_attempted'] = after > before
                    if emit is not None:
                        emit(deepcopy(row))
            selector._request = observed

    def __getattr__(self, name):
        return getattr(self._selector, name)

    def __call__(self, *args, **kwargs):
        return self._invoke(*args, **kwargs)


def call_observations(selector, stages, attempts, budget, planner_calls):
    execution = budget.report() if budget is not None else {'llm_calls': 0, 'events': []}
    counted = all(type(s.get('api_attempted')) is bool for s in stages)
    # No intercepted request despite an actual selector invocation is unobserved,
    # not proof of zero API calls. An explicit preflight error is still an error.
    known = counted and (bool(stages) or not attempts)
    api = sum(s.get('api_attempted') is True for s in stages) if known else None
    return execution, {
        'decision_calls': api,
        'decision_api_attempts': api,
        'decision_budget_events': sum(e.get('name') == 'llm.decision' for e in execution.get('events', [])),
        'decision_invocations': len(attempts),
        'primary_decision_calls': sum(s.get('name') == 'supervisor_primary' and s.get('api_attempted') is True for s in stages) if known else None,
        'additional_decision_calls': sum(s.get('name') == 'supervisor_additions' and s.get('api_attempted') is True for s in stages) if known else None,
        'planner_calls': planner_calls,
    }


def _ids(value):
    return isinstance(value, (list, tuple)) and all(isinstance(x, str) and bool(x) for x in value)


def loaded_templates(actual):
    """Read only the runtime gate and binding event, never execution_plan or task contents.

    Direct paths publish a template gate; semantic paths must have a real
    template_recipe_bound event and matching locked gate, not a raw model answer.
    Branch metadata is selected template identity, not downstream agent wiring.
    """
    gate = actual.get('template_gate') or {}
    effective = actual.get('effective_template')
    if not isinstance(gate, dict) or gate.get('template_id') != effective or not effective:
        return None
    events = [e for e in actual.get('trace', []) if isinstance(e, dict) and e.get('node') == 'template_recipe_bound']
    if events:
        event = events[-1]
        data = event.get('output') or event.get('data') or event.get('detail')
        if not isinstance(data, dict) or gate.get('execution_mode') != 'locked_adaptive' or gate.get('decision') != 'direct':
            return None
        ids = data.get('template_ids')
        if not _ids(ids) or not ids or ids != gate.get('continuity_template_ids') or effective not in ids:
            return None
        branches = gate.get('selected_branch_templates') or []
        if not isinstance(branches, list):
            return None
        unscoped = list(ids)
        scoped = []
        for b in branches:
            if not isinstance(b, dict) or b.get('template_id') not in unscoped or not isinstance(b.get('scenario_id'), str) or not b['scenario_id']:
                return None
            unscoped.remove(b['template_id'])
            scoped.append(b['template_id'] + '@' + b['scenario_id'])
        return {'source': 'template_recipe_bound', 'template_ids': list(ids),
                'selection_keys': unscoped + scoped, 'scenario': gate.get('scenario_template_id') or 'PASS'}
    if gate.get('decision') == 'direct' and gate.get('execution_mode') != 'locked_adaptive' and not actual.get('decision_attempts') and not actual.get('decisions'):
        return {'source': 'direct_template_gate', 'template_ids': [effective], 'selection_keys': [effective],
                'scenario': effective if effective in actual.get('registered_scenario_templates', []) else 'PASS'}
    return None


def _match(keys, alternatives):
    return keys is not None and any(_ids(alt) and Counter(keys) == Counter(alt) for alt in alternatives)


def grade_template_calls(expected, actual, calls, *, semantic_reuse=False):
    """Only Decision selection, call counts and loaded template IDs may affect score."""
    checks, metrics = [], {}
    def score(name, group, passed, want=None, got=None, metric=None):
        checks.append(check(name, group, passed, expected=want, actual=got, critical=True))
        if metric is not None:
            metrics[metric] = checks[-1]['score']

    oracle = expected.get('decision_oracle') or {}
    gold = oracle.get('selection_sets') or []
    templates = expected.get('template_sets') or [[x.split('@', 1)[0] for x in alt] for alt in gold]
    calls_gold = dict(expected.get('call_oracle') or {})
    n = calls.get('decision_api_attempts')
    p = calls.get('primary_decision_calls')
    a = calls.get('additional_decision_calls')
    stages = actual.get('decision_stages') or []
    order = [s.get('name') for s in stages if s.get('api_attempted') is True]
    reuse = None
    reuse_observation = actual.get('semantic_reuse')
    if semantic_reuse:
        primary_stages = [s for s in stages if s.get('name') == 'supervisor_primary' and s.get('api_attempted') is True]
        raw_primary = primary_stages[0].get('response') if len(primary_stages) == 1 and primary_stages[0].get('status') == 'returned' else None
        reuse = reuse_expectations(gold, _selection_keys(raw_primary), reuse_observation)
        if reuse is not None and any('@' in key for alt in gold for key in alt) and calls_gold.get('primary_decision_calls') == 1:
            # A full, independently correct first selection requires one call.
            # A genuine residual purpose requires two. Do not accept 1..2 blindly.
            needed = int(reuse['needs_additional'])
            for key, value in (('decision_api_attempts', 1 + needed), ('additional_decision_calls', needed)):
                if key in calls_gold:
                    calls_gold[key] = value
    expected_orders = [[], ['supervisor_primary'], ['supervisor_primary', 'supervisor_additions']]
    score('calls.stage_order', 'efficiency', None if n is None else order in expected_orders and len(order) == n, expected_orders, order)
    score('calls.bounded_decision', 'efficiency', None if n is None else 0 <= n <= 2 and p is not None and a is not None and p+a == n, '0..2', n)
    score('calls.no_planner', 'efficiency', None if calls.get('planner_calls') is None else calls['planner_calls'] == 0, 0, calls.get('planner_calls'), 'strict_no_planner')
    for key in ('decision_api_attempts', 'primary_decision_calls', 'additional_decision_calls', 'planner_calls'):
        if key not in calls_gold:
            # Historic max limits are used only for the model roles, not agents.
            legacy = 'max_decision_calls' if key == 'decision_api_attempts' else 'max_'+key
            limit = expected.get(legacy)
            if limit is not None:
                got = calls.get(key)
                score('calls.limit.'+key, 'efficiency', None if got is None else got <= limit, limit, got)
            continue
        got = calls.get(key)
        score('calls.exact.'+key, 'efficiency', None if got is None else got == calls_gold[key], calls_gold[key], got, key+'_exact_match')
    if n == 0:
        checks.append(na('decision.primary', 'decision', 'Direct deterministic path; no Decision API call'))
        checks.append(na('decision.additional', 'decision', 'No additional Decision API call'))
    else:
        primary = [s for s in stages if s.get('name') == 'supervisor_primary' and s.get('api_attempted') is True]
        extra = [s for s in stages if s.get('name') == 'supervisor_additions' and s.get('api_attempted') is True]
        primary_alts = [[x for x in alt if '@' not in x] for alt in gold]
        raw = primary[0].get('response') if len(primary) == 1 and primary[0].get('status') == 'returned' else None
        keys = _selection_keys(raw)
        if gold:
            if semantic_reuse:
                primary_alts = primary_alternatives(gold)
                keys = reuse['primary_keys'] if reuse is not None else keys
                primary_ok = (reuse is not None and isinstance(raw, dict)
                              and raw.get('route') in oracle.get('routes', ['template'])
                              and reuse_observation.get('route') == raw.get('route'))
                score('decision.primary', 'decision', primary_ok if n is not None and raw is not None else None,
                      primary_alts, keys, 'primary_decision_exact_match')
                additional_alts = reuse['remaining'] if reuse is not None else []
                if reuse is not None:
                    needed = reuse['needs_additional']
                    score('decision.additional_necessity', 'decision',
                          reuse_observation.get('additional_required') is needed and bool(extra) == needed,
                          needed, {'called': bool(extra), 'unresolved': reuse_observation.get('additional_required')},
                          'second_stage_necessity_accuracy')
            else:
                primary_ok = isinstance(raw, dict) and raw.get('route') in oracle.get('routes', ['template']) and _match(keys, primary_alts)
                score('decision.primary', 'decision', primary_ok if n is not None and raw is not None else None, primary_alts, keys, 'primary_decision_exact_match')
                matching = [alt for alt in gold if _match(keys, [[x for x in alt if '@' not in x]])]
                additional_alts = [[x for x in alt if '@' in x] for alt in matching]
                if matching:
                    needs = {bool(alt) for alt in additional_alts}
                    if len(needs) == 1:
                        score('decision.additional_necessity', 'decision', bool(extra) == next(iter(needs)), next(iter(needs)), bool(extra), 'second_stage_necessity_accuracy')
            if extra:
                r = extra[0].get('response') if len(extra) == 1 and extra[0].get('status') == 'returned' else None
                additional = _selection_keys(r)
                score('decision.additional', 'decision', _match(additional, additional_alts) if r is not None else None, additional_alts, additional, 'additional_decision_exact_match')
            else:
                checks.append(na('decision.additional', 'decision', 'No second model response'))
            decisions = actual.get('decisions') or []
            merged = decisions[-1] if len(decisions) == 1 else None
            final_keys = _selection_keys(merged)
            score('decision.merged', 'decision', (isinstance(merged, dict) and merged.get('kind') in oracle.get('routes', ['template']) and _match(final_keys, gold)) if raw is not None or merged is not None else None, gold, final_keys, 'decision_observed_exact_match')
            metrics['decision_attempt_exact_match'] = checks[-1]['score']
        else:
            checks.append(check('decision.oracle_available', 'decision', note='No independent Decision oracle'))
    if templates:
        loaded = loaded_templates(actual)
        got = loaded['template_ids'] if loaded else None
        score('template.loaded', 'template', _match(got, templates), templates, got, 'applied_template_exact_match')
        if gold:
            scoped = loaded['selection_keys'] if loaded else None
            score('template.selection_identity', 'template', _match(scoped, gold), gold, scoped, 'loaded_selection_exact_match')
        if oracle.get('scenario') is not None:
            got_scenario = loaded['scenario'] if loaded else None
            score('template.scenario', 'template', got_scenario == oracle['scenario'], oracle['scenario'], got_scenario, 'scenario_selection_accuracy')
    else:
        checks.append(check('template.oracle_available', 'template', note='No independent template oracle'))
    return checks, metrics
