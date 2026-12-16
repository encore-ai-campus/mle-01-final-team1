"""Evaluation-only v1 wire double. Never executes Profile or reads gold answers."""
from copy import deepcopy

VERSION = 'profile.prepare_context.v1'
GROUPS = ('required', 'optional', 'conditional')
LEGACY = {'profile_agent', 'get_profile_fields', 'retrieve_memory', 'load_memory_context', 'load_advice_snapshot'}


def key(row):
    return row['scope'], row['field']


def memory_requested(req):
    return bool(req.get('allow_long_term_memory') and any(
        m.get('policy') != 'none' and m.get('allow_long_term')
        for m in req.get('memory_scopes', [])))


class MockContext:
    """Use only independently supplied state, known facts, and input fixture.

    Unknown required fields are not asserted missing unless the fixture explicitly
    supplies their status. A default unknown produces an unavailable result and
    marks dependent plan/clarification scores as unmeasured.
    """
    def __init__(self, inp, profile):
        self.fixture = deepcopy(inp.get('context_fixture', {}))
        self.profile = deepcopy(profile)
        self.unsupported = []
        self.requests = []

    def __call__(self, req):
        self.requests.append(deepcopy(req))
        if req.get('contract_version') != VERSION or req.get('operation') != 'prepare_context':
            raise ValueError('Unexpected prepare_context contract')
        if {'user_id', 'authenticated_user_id', 'allow_save'} & req.keys():
            raise ValueError('Identity or write permission in wire request')
        known = {key(r): deepcopy(r) for r in req['known_information']}
        answers = {key(r): r for r in req['validated_answers']}
        facts = {key(r): r for r in self.fixture.get('facts', [])}
        gaps = {key(r): r['status'] for r in self.fixture.get('missing', [])}
        resolved, missing, questions, contexts = [], [], [], []
        seen = set()
        for group in ('required', 'optional'):
            for row in req[group + '_fields']:
                k = key(row)
                if k in seen:
                    raise ValueError('Duplicate scoped request')
                seen.add(k)
                scope, field = k
                if k in answers:
                    answer = answers[k]
                    fact = {'scope': scope, 'field': field, 'value': answer['value'],
                            'source': 'user_confirmation', 'source_ref': answer['question_id']}
                elif k in facts:
                    fact = deepcopy(facts[k])
                    if fact.get('source') == 'current_message':
                        if not fact.get('quote') or fact['quote'] not in req['latest_user_message']:
                            raise ValueError('Fixture source quote is absent')
                        fact['source_ref'] = req['turn_id']
                elif k in known:
                    fact = deepcopy(known[k])
                elif scope == 'authenticated_profile' and '.' in field:
                    domain, name = field.split('.', 1)
                    values = self.profile.get(domain, {})
                    fact = {'scope': scope, 'field': field, 'value': values[name],
                            'source': 'authenticated_profile', 'source_ref': req['request_id']} if name in values and values[name] is not None else None
                else:
                    fact = None
                if fact is not None:
                    resolved.append(deepcopy(fact))
                    continue
                status = gaps.get(k)
                if status is None and scope == 'authenticated_profile' and '.' in field:
                    domain, name = field.split('.', 1)
                    if name in self.profile.get(domain, {}) and self.profile[domain][name] is None:
                        status = 'missing'
                if status is None:
                    status = 'unavailable'
                    if group == 'required':
                        self.unsupported.append('unobserved_required:' + scope + ':' + field)
                missing.append({'scope': scope, 'field': field, 'status': status})
                if group == 'required' and status in {'missing', 'ambiguous', 'invalid', 'conflict'} and req['allow_user_question']:
                    questions.append({'scope': scope, 'fields': [field], 'question': field + ' 값을 알려주세요.'})
        configured = {r['scope']: r for r in self.fixture.get('memory_context', [])}
        for spec in req['memory_scopes']:
            scope, policy = spec['scope'], spec['policy']
            allowed = policy != 'none' and spec['allow_long_term'] and req['allow_long_term_memory']
            if allowed and scope in configured:
                context = deepcopy(configured[scope])
            else:
                context = {'scope': scope, 'retrieval_status': 'no_match' if allowed else 'not_requested',
                           'reference_status': 'unresolved' if policy == 'required' else 'not_required',
                           'items': [], 'reference_summary': ''}
                if allowed and policy == 'required':
                    self.unsupported.append('unobserved_required_memory:' + scope)
            contexts.append(context)
        blocking = any(r['status'] == 'unavailable' and key(r) in {key(x) for x in req['required_fields']} for r in missing)
        memory_gap = any(m['policy'] == 'required' and c['reference_status'] != 'resolved'
                         for m, c in zip(req['memory_scopes'], contexts))
        status = 'waiting_for_user' if questions else 'failed' if blocking or memory_gap else 'ready_with_gaps' if missing else 'ready'
        return {**{k: req[k] for k in ('contract_version', 'request_id', 'consultation_id', 'turn_id')},
                'status': status, 'resolved_information': resolved, 'missing_information': missing,
                'pending_questions': questions, 'memory_context': contexts, 'profile_updates': []}


def call_counts(port_calls):
    integrated = [c for c in port_calls if c['port'] == 'prepare_context']
    old_profile = sum(c['port'] in {'profile_agent', 'get_profile_fields'} for c in port_calls)
    old_memory = sum(c['port'] in {'retrieve_memory', 'load_memory_context'} for c in port_calls)
    # Preserve legacy caps as logical profile/memory requests, not DB I/O.
    personal = sum(any(r.get('scope') == 'authenticated_profile' for g in ('required', 'optional')
                       for r in c['request'].get(g + '_fields', [])) for c in integrated)
    memory = sum(memory_requested(c['request']) for c in integrated)
    return {'context_prepare_calls': len(integrated), 'legacy_profile_calls': old_profile,
            'legacy_memory_calls': old_memory, 'integrated_memory_requests': memory,
            'profile_calls': old_profile + personal, 'memory_calls': old_memory + memory}


def grade_wire(actual, source, check):
    """Compare observed wire to actual composer. No generated request substitutes."""
    rows = []
    calls = actual.get('port_calls', [])
    composed = {x['request']['request_id']: x['request'] for x in actual.get('composed_requests', []) if x.get('request')}
    seen = set()
    for call in calls:
        if call['port'] != 'prepare_context':
            continue
        req = call['request']
        ident = req.get('request_id')
        orig = composed.get(ident)
        identity = (req.get('contract_version') == VERSION and req.get('operation') == 'prepare_context'
                    and req.get('turn_id') == source.get('turn_id') and req.get('consultation_id') == source.get('consultation_id')
                    and not ({'user_id', 'authenticated_user_id', 'allow_save'} & req.keys()) and ident not in seen)
        seen.add(ident)
        rows.append(check('context.wire_identity', 'context', identity, critical=True))
        if orig is None:
            rows.append(check('context.wire_projection', 'requirements', note='Composer observation unavailable'))
        else:
            matches = all(req.get(g + '_fields') == orig.get(g + '_information') for g in GROUPS)
            matches = matches and req.get('template_ids') == orig.get('template_ids') and req.get('objectives') == orig.get('objectives')
            matches = matches and req.get('memory_scopes') == orig['memory']['scopes'] and req.get('memory_policy') == orig['memory']['policy']
            matches = matches and req.get('allow_long_term_memory') == (orig['memory']['policy'] != 'none' and orig['memory']['allow_long_term'])
            rows.append(check('context.wire_projection', 'requirements', matches, critical=True))
        answers = {(r['scope'], r['field']): r['value'] for r in req.get('validated_answers', [])}
        known = {(r['scope'], r['field']): r['value'] for r in req.get('known_information', [])}
        rows.append(check('context.validated_answer_preserved', 'requirements', all(k not in known or known[k] == v or k[0] == 'authenticated_profile' for k, v in answers.items()), critical=True))
        response = call.get('response')
        if isinstance(response, dict):
            rows.append(check('context.no_mock_write', 'context', response.get('profile_updates') == [], critical=True))
            later = calls[calls.index(call) + 1:]
            rows.append(check('context.no_duplicate_legacy_memory', 'context', not any(c['port'] in {'retrieve_memory', 'load_memory_context', 'load_advice_snapshot'} for c in later), critical=True))
            # Already known/requested fields must not be asked again by Supervisor.
            resolved = {r['field'] for r in response.get('resolved_information', [])}
            still_missing = {r['field'] for r in response.get('missing_information', [])}
            pending = {f for q in (actual.get('state_patch') or {}).get('pending_input', []) if q.get('status') == 'pending' for f in q.get('fields', [])}
            rows.append(check('context.no_known_requestion', 'requirements', not (resolved - still_missing) & pending, critical=True))
    if len(seen) > 1:
        rows.append(check('context.single_prepare_per_turn', 'context', False, actual=len(seen), critical=True))
    return rows


def defer_mock_dependent(checks, metrics, limitations, actual):
    """Do not count an unprovided Profile fixture as a Supervisor plan error."""
    if not limitations or actual.get('next_node') == 'plan_validator':
        return
    names = {'route', 'oracle.publish_policy', 'oracle.required_branch_roles', 'oracle.published_branch_layout',
             'oracle.published_options', 'oracle.pending_input', 'oracle.valid_wait', 'oracle.partial_scope',
             'clarification_contract', 'clarification_fields', 'no_redundant_questions', 'required_agents',
             'allowed_agents', 'agent_selection', 'branch_count', 'max_scenarios', 'oracle.applied_templates',
             'intent_and_constraints'}
    for row in checks:
        if row['name'] in names or row['name'].startswith(('instruction:', 'req_')):
            row.update(status='review', score=None, note='Dependent on unavailable independent Profile fixture; original evidence retained')
    for name in ('plan_accuracy', 'agent_selection_f1', 'oracle_branch_exact_match', 'oracle_options_match', 'clarification_fields_f1', 'applied_template_exact_match'):
        metrics.pop(name, None)
