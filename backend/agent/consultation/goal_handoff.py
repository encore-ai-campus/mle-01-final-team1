"""Server-owned handoff for an already validated multi-goal native recipe.

This does not select a template, search a catalogue, write a Profile or
calculate interest. The specialist receives exactly one goal and, if present,
the candidate belonging to that goal's search task.
"""
from copy import deepcopy
import re

from agent.contracts.scoped_fund import digest

KEY = 'goal_allocation_v1'
SCOPE = 'goal_scope_v1'


def product_requested(question):
    if re.search(r'원금\s*(?:기준|만(?:으로)?)|이자(?:는|를)?\s*(?:제외|없이|빼고)|배분만|상품\s*추천\s*없이', question):
        return False
    return bool(re.search(r'추천|상품|적금|금리|이자|수익', question))


def contribution_timing(question):
    beginning = re.search(r'가입일(?:에)?\s*(?:첫\s*)?납입|첫\s*납입(?:은|이|을)?\s*가입일|(?:매달|매월|월)\s*(?:초|1일|첫날)', question)
    end = re.search(r'(?:매달|매월|월)\s*(?:말|말일|마지막\s*날)', question)
    if beginning and end:
        raise ValueError('GOAL_TIMING_AMBIGUOUS')
    return ('beginning', beginning[0]) if beginning else ('end', end[0]) if end else (None, None)


def build_record(source, question, choice_quote, facts, draft, tasks, prefix=''):
    """Bind the existing recipe to the current Profile-validated inputs."""
    from agent.consultation.scope import registry_for, roadmap_seed_values
    from agent.supervisor.planning.allocation import allocate_goals

    context = source.get('consultation_context') or {}
    registry = registry_for(source)
    turn = source.get('turn_id') if source.get('phase') == 'planning' else context.get('scoped_original_turn_id')
    verified = roadmap_seed_values(registry, question, turn)
    required = ('goals', 'monthly_budget_krw', 'initial_savings_krw')
    values = {k: (facts.get(k) or {}).get('value') for k in required}
    if not verified or values['goals'] != verified.get('goals'):
        raise ValueError('GOAL_SOURCE_UNVERIFIED')
    for field in required:
        row = facts.get(field) or {}
        if field in verified and values[field] != verified[field]:
            raise ValueError('GOAL_FACT_CONFLICT')
        if (field not in verified and (row.get('source') not in {'user_confirmation', 'current_message', 'validated_session'}
                                      or not row.get('source_ref'))):
            raise ValueError('GOAL_SCALAR_UNVERIFIED')
    budget, initial = values['monthly_budget_krw'], values['initial_savings_krw']
    if type(budget) is not int or budget <= 0 or type(initial) is not int or initial < 0:
        raise ValueError('GOAL_BUDGET_INVALID')
    allocation = allocate_goals(values['goals'], budget, initial)
    if not allocation or draft.get('goal_allocation') != allocation:
        raise ValueError('GOAL_RECIPE_ALLOCATION_MISMATCH')
    timing, timing_quote = contribution_timing(choice_quote)
    tax_quotes = list(dict.fromkeys(re.findall(r'(?:세율|이자소득세)\s*(?:은|는|:)?\s*(\d{1,2}(?:\.\d+)?\s*%)', choice_quote)))
    if len(tax_quotes) > 1:
        raise ValueError('GOAL_TAX_AMBIGUOUS')
    tax_quote = tax_quotes[0] if tax_quotes else None
    source_goals = registry['goals']
    by_id = {t['task_id']: t for t in tasks}
    goals, owners, paths = {}, {}, []
    for row in allocation['goals']:
        index = int(row['goal_id'].split('_')[1]) - 1
        original = source_goals[index]
        amount = registry['facts'][original['amount_ref']]
        term = registry['facts'][original['term_ref']]
        if (original['label'] != row['label'] or amount['value'] != row['target_krw']
                or term['value'] != row['term_months'] or amount['quote'] not in choice_quote
                or term['quote'] not in choice_quote or original['label'] not in choice_quote):
            raise ValueError('GOAL_QUOTE_OWNER_MISMATCH')
        fid = prefix + row['goal_id'] + '_fund'
        sid = prefix + row['goal_id'] + '_search' if row['base_fixed_krw'] > 0 else None
        fund = by_id.get(fid) or {}
        if fund.get('agent') != 'fund' or fund.get('scenario_id') is not None:
            raise ValueError('GOAL_FUND_TASK_MISSING')
        ids = [fid]
        if sid:
            search = by_id.get(sid) or {}
            spec = search.get('search_spec') or {}
            if (search.get('agent') != 'product' or spec.get('product_types') != ['savings']
                    or spec.get('requested_limit') != 1 or fund.get('candidate_source_task_id') != sid
                    or fund.get('depends_on') != [sid]
                    or not any(f.get('field') == 'term_months' and f.get('op') == 'eq'
                               and f.get('value') == row['term_months'] for f in spec.get('filters', []))):
                raise ValueError('GOAL_SEARCH_EDGE_MISMATCH')
            ids.insert(0, sid)
        elif fund.get('depends_on') or fund.get('candidate_source_task_id'):
            raise ValueError('GOAL_UNEXPECTED_DEPENDENCY')
        ref = original['goal_ref']
        topups = sum((item['to_month'] - item['from_month'] + 1) * item['separate_topup_krw']
                     for item in row['schedule'])
        if row['initial_allocated_krw'] + row['base_fixed_krw'] * row['term_months'] + topups != row['principal_at_deadline_krw']:
            raise ValueError('GOAL_ALLOCATION_CONSERVATION')
        fallback = prefix + row['goal_id'] + '_principal' if sid else None
        goals[ref] = {
            'label': row['label'], 'target_amount_krw': row['target_krw'], 'term_months': row['term_months'],
            'initial_goal_assets_krw': row['initial_allocated_krw'],
            'monthly_contribution_krw': row['base_fixed_krw'], 'separate_topup_principal_krw': topups,
            'amount_fact': deepcopy(amount), 'term_fact': deepcopy(term),
            'search_task_id': sid, 'fund_task_id': fid, 'fallback_task_id': fallback,
        }
        for task_id in ids:
            owners[task_id] = ref
        if fallback:
            owners[fallback] = ref
        paths.append({'template_id': 'multi_goal_planning', 'path': 'base',
                      'task_ids': ids + ([fallback] if fallback else [])})
    if set(by_id) != {tid for tid in owners if not tid.endswith('_principal')}:
        raise ValueError('GOAL_UNEXPECTED_TASK')
    # Do not duplicate the entire question or a sibling goal's quotes.
    body = {'version': 1, 'consultation_id': source['consultation_id'], 'turn_id': source['turn_id'],
            'original_turn_id': turn, 'source_digest': registry['source_digest'],
            'goals': goals, 'owners': owners, 'timing': timing, 'timing_quote': timing_quote, 'tax_quote': tax_quote,
            'amount_basis': 'net' if re.search(r'세후', choice_quote) else 'gross',
            'rate_basis': 'max_rate' if re.search(r'최고금리|우대금리\s*(?:충족|적용)', choice_quote) else 'base_rate'}
    return {**body, 'digest': digest(body)}, paths


def record_for(state):
    from agent.consultation.scope import registry_for
    rec = (state.get('consultation_context') or {}).get(KEY)
    if rec is None:
        return None
    if (not isinstance(rec, dict) or rec.get('version') != 1
            or rec.get('consultation_id') != state.get('consultation_id')
            or rec.get('source_digest') != registry_for(state).get('source_digest')
            or rec.get('digest') != digest({k: v for k, v in rec.items() if k != 'digest'})):
        raise ValueError('GOAL_HANDOFF_IDENTITY')
    # A later clarification may reuse unchanged goal facts, never a stale goal.
    reg = registry_for(state)
    for ref, goal in rec['goals'].items():
        original = next((g for g in reg.get('goals', []) if g['goal_ref'] == ref), None)
        if (not original or reg['facts'].get(original['amount_ref']) != goal['amount_fact']
                or reg['facts'].get(original['term_ref']) != goal['term_fact']):
            raise ValueError('GOAL_HANDOFF_SOURCE_CHANGED')
    return rec


def project(state, task):
    record = record_for(state)
    if record is None:
        return None
    candidate_scope = task.get('candidate_scope') or {}
    logical = candidate_scope.get('template_task_id') or task['task_id']
    ref = record['owners'].get(logical)
    if ref is None:
        return None
    goal = record['goals'][ref]
    kind = ('search' if logical == goal['search_task_id'] else
            'fallback' if logical == goal['fallback_task_id'] else 'fund')
    source = goal['search_task_id'] if kind == 'fund' else None
    if task.get('scenario_id') is not None:
        raise ValueError('GOAL_SCENARIO_MISMATCH')
    if kind == 'search':
        spec = task.get('search_spec') or {}
        if (task['agent'] != 'product' or task.get('depends_on')
                or spec.get('product_types') != ['savings']
                or not any(f.get('field') == 'term_months' and f.get('op') == 'eq'
                           and f.get('value') == goal['term_months'] for f in spec.get('filters', []))):
            raise ValueError('GOAL_SEARCH_SCOPE')
    elif (task['agent'] != 'fund' or task.get('candidate_source_task_id') != source
          or task.get('depends_on') != ([source] if source else [])):
        raise ValueError('GOAL_FUND_SCOPE')
    quotes = list(dict.fromkeys(q for q in [goal['amount_fact']['quote'], goal['term_fact']['quote'],
                                           record['timing_quote'], record['tax_quote']] if q))
    body = {'version': 1, 'goal_ref': ref, 'goal_label': goal['label'], 'kind': kind,
            'logical_task_id': logical, 'task_id': task['task_id'], 'run_id': task.get('run_id'),
            'plan_revision': (state.get('execution_plan') or {}).get('revision'),
            'source_task_id': source, 'source_turn_id': record['original_turn_id'],
            'record_digest': record['digest'], 'source_quotes': quotes,
            'timing': record['timing'], 'tax_quote': record['tax_quote'], 'amount_basis': record['amount_basis'], 'rate_basis': record['rate_basis'],
            **{k: goal[k] for k in ('target_amount_krw', 'term_months', 'initial_goal_assets_krw',
                                   'monthly_contribution_krw', 'separate_topup_principal_krw')}}
    facts = {'term_months': deepcopy(goal['term_fact']), 'target_amount_krw': deepcopy(goal['amount_fact']),
             'monthly_contribution_krw': {'value': goal['monthly_contribution_krw'], 'source': 'derived',
                                          'source_turn_id': record['original_turn_id'], 'entity_ref': ref,
                                          'derivation': 'verified_goal_allocation'}}
    return {**facts, SCOPE: {**body, 'digest': digest(body)}}


def verify_fund_scope(request):
    raw = (request.get('consultation_inputs') or {}).get(SCOPE)
    if raw is None:
        return None
    if (not isinstance(raw, dict) or raw.get('version') != 1 or raw.get('kind') not in ('fund', 'fallback')
            or raw.get('digest') != digest({k: v for k, v in raw.items() if k != 'digest'})
            or any(raw.get(k) != request.get(k) for k in ('task_id', 'run_id', 'plan_revision', 'source_quotes'))
            or request.get('scenario_id') is not None):
        raise ValueError('GOAL_FUND_INPUT_IDENTITY')
    facts = request.get('consultation_inputs') or {}
    for field in ('monthly_contribution_krw', 'term_months', 'target_amount_krw'):
        if (facts.get(field) or {}).get('value') != raw.get(field):
            raise ValueError('GOAL_FUND_FACT_MISMATCH')
    for field in ('target_amount_krw', 'initial_goal_assets_krw', 'monthly_contribution_krw',
                  'separate_topup_principal_krw', 'term_months'):
        if type(raw.get(field)) is not int or raw[field] < 0:
            raise ValueError('GOAL_FUND_VALUE_INVALID')
    if not raw.get('goal_ref') or raw['term_months'] <= 0 or raw['target_amount_krw'] <= 0:
        raise ValueError('GOAL_FUND_VALUE_INVALID')
    candidate_scope = request.get('candidate_scope') or {}
    if raw['logical_task_id'] != (candidate_scope.get('template_task_id') or request['task_id']):
        raise ValueError('GOAL_FUND_LOGICAL_IDENTITY')
    source = raw['source_task_id']
    if source:
        if (candidate_scope.get('source_task_id') != source
                or candidate_scope.get('plan_revision') != request['plan_revision']
                or not candidate_scope.get('rate_option_id')
                or set(request.get('upstream_results') or {}) != {source}):
            raise ValueError('GOAL_FUND_CANDIDATE_IDENTITY')
    elif candidate_scope or request.get('upstream_results'):
        raise ValueError('GOAL_FUND_UNEXPECTED_CANDIDATE')
    return raw


def add_fallbacks(plan, state, results, scenario, validate):
    """Preserve original failed work; add bounded principal-only work for that goal."""
    record = record_for(state)
    if not record:
        return plan, []
    result = deepcopy(plan)
    added = []
    by_id = {t['task_id']: t for t in plan['tasks']}
    for goal in record['goals'].values():
        sid, fid, fallback = (goal[k] for k in ('search_task_id', 'fund_task_id', 'fallback_task_id'))
        if not fallback or fallback in by_id:
            continue
        search = by_id.get(sid) or {}
        output = results.get(sid) or {}
        same = (output.get('task_id') == sid and output.get('run_id') == search.get('run_id')
                and output.get('plan_revision') == plan['revision'])
        empty = same and search.get('status') == 'completed' and not (output.get('data') or {}).get('candidates')
        children = [t for t in plan['tasks']
                    if (t.get('candidate_scope') or {}).get('template_task_id', t['task_id']) == fid]
        failed = search.get('status') == 'failed' or empty or (children and all(
            t.get('status') in ('failed', 'skipped', 'needs_input') for t in children))
        if not failed:
            continue
        task = {'task_id': fallback, 'agent': 'fund', 'objective': f"{goal['label']} 목표의 원금 기준 조건부 계획. 상품 이자 미반영.",
                'scenario_id': None, 'depends_on': [], 'status': 'pending', 'run_id': None}
        candidate = {**result, 'tasks': [*result['tasks'], task]}
        try:
            validate(candidate, scenario)
        except (ValueError, TypeError, KeyError):
            continue
        result = candidate
        added.append(fallback)
    return result, added
