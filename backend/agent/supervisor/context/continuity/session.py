"""Small server-owned snapshot. Never restores a plan, DB profile or old agent output.

The existing authenticated session owns lifetime and access. The snapshot is
only a reference for classification and Profile validation, not an execution
input or a second memory store.
"""
from copy import deepcopy
import re

CONTEXTUAL_TEMPLATES = frozenset({
    'product_eligibility', 'product_based_calculation',
    'policy_benefit_projection', 'savings_capacity_planning',
})
TARGET_DOMAINS = {
    'product_eligibility': frozenset({'product'}),
    'product_based_calculation': frozenset({'product'}),
    'policy_benefit_projection': frozenset({'product', 'policy'}),
}
# These expressions only gate an authenticated prior-advice read. They are not
# intent classifiers and do not choose a financial template.
_PRIOR = re.compile(r'아까|방금|직전|앞에서|앞서|이전에|추천한|추천해\s*준|알려\s*준|저번|(?:그|이|저|위의?)\s*(?:상품|적금|예금|정책|지원금|후보|대출)|(?:첫|두|세|네|[1-9]\d*)\s*(?:번\s*째|번째|번\b)')
_ORDINAL = re.compile(r'(?:첫|두|세|네|[1-9]\d*)\s*(?:번\s*째|번째|번\b)')
_AMBIGUOUS_PRIOR = re.compile(r'말고|제외|빼고|다른|나머지|각각|모두|비교|(?:두|세|네|[2-9]\d*)\s*개')
_SINGULAR_PRIOR = re.compile(r'(?:그|이|위의?)\s*(?:상품|적금|예금|대출|정책|지원금|후보)|(?:아까|방금|직전|앞에서|이전에|추천한|추천해\s*준|알려\s*준).*?(?:상품|적금|예금|대출|정책|지원금|후보)')
_GENERIC = re.compile(r'^(?:(?:그|이|저|아까|방금|직전|앞서|앞에서|이전에|위의?)\s*)?(?:(?:추천(?:한|받은|해\s*준|해주신)|알려\s*준|보여\s*준)\s*)?(?:상품|적금|예금|대출|정책|지원금|지원\s*사업|후보|은행|것)$')


KEY = 'active_consultation_v1'
MAX_TEMPLATES = 4
MAX_FIELDS = 24
# Only one unbranched monetary scope can be carried by the existing dispatcher.
CARRY_SCOPES = {'savings_principal', 'saving_recommendation', 'deposit_allocation', 'financial_goal'}
COEXIST = CARRY_SCOPES | {'policy_eligibility', 'policy_portfolio'}


def _text(x, limit=300):
    return x[:limit] if isinstance(x, str) else ''


def _ids(ids):
    from agent.supervisor.planning.tasks.registry import REGISTRY
    if (not isinstance(ids, list) or not 1 <= len(ids) <= MAX_TEMPLATES
            or any(not isinstance(t, str) or t not in REGISTRY or t == 'custom' for t in ids)
            or len(set(ids)) != len(ids)):
        return []
    return list(ids)


def _branch_rows(scenario):
    raw = (scenario or {}).get('scenarios') or []
    if not isinstance(raw, list) or len(raw) > 3:
        return []
    rows = []
    for b in raw:
        if not isinstance(b, dict): return []
        sid = b.get('id'); label = b.get('label')
        if not isinstance(sid, str) or not sid or len(sid)>100 or not isinstance(label,str) or not label.strip(): return []
        if any(r['id']==sid for r in rows): return []
        rows.append({'id':sid, 'label':_text(label,120)})
    return rows


def capture_active(result):
    """Called on a terminal response by the server session, not by a model.

    Failed/unverified responses clear the active snapshot. Existing pending state
    remains the authority for waiting turns. No prior contract/branch facts are
    automatically copied into a later turn.
    """
    from agent.supervisor.planning.tasks.registry import REGISTRY
    if not isinstance(result,dict): return None
    advice=result.get('final_advice') or {}; plan=result.get('execution_plan') or {}
    if (advice.get('validation')!='passed' or not isinstance(advice.get('advice_id'),str) or not advice['advice_id']
            or not plan.get('tasks') or result.get('phase') in {'waiting_for_user','failed'}):
        return None
    # An optional question left next to a delivered answer blocks nothing: the
    # next message is a new turn, so it still needs this reference.
    report=result.get('workflow_report') or {}; gate=report.get('template_gate') or {}
    ids=_ids(gate.get('continuity_template_ids'))
    if not ids: return None
    cid=result.get('consultation_id'); turn=result.get('turn_id')
    if not isinstance(cid,str) or not cid or not isinstance(turn,str) or not turn: return None
    intent=result.get('intent') or {}; scenario=result.get('scenario_state') or {}
    branches=_branch_rows(scenario)
    if scenario.get('scenarios') and not branches: return None
    snapshot={'version':1,'consultation_id':cid,'source_turn_id':turn,
              'advice_ref':_text(advice['advice_id'],200),'template_ids':ids,
              'objective':_text(intent.get('purpose'),300),'scenarios':branches,
              'prior_facts':[]}
    # Profile owns semantics. The session only retains validated original rows
    # from the common State, not any data extracted from AI advice or a DB read.
    money=[t for t in ids if t in CARRY_SCOPES]
    if branches or len(money)!=1 or not set(ids)<=COEXIST: return snapshot
    tid=money[0]
    allowed={r.field for r in REGISTRY[tid].requirements if r.source in {'user','consultation'} and r.stage!='evidence'}
    facts=(result.get('consultation_context') or {}).get('facts') or {}
    from agent.consultation.clarification import valid_fact
    for field in sorted(allowed):
        row=facts.get(field)
        if (not isinstance(row,dict) or row.get('source')!='user_reported'
                or not isinstance(row.get('source_turn_id'),str) or not row['source_turn_id']
                or not isinstance(row.get('quote'),str) or not 0<len(row['quote'])<=500
                or type(row.get('value')) not in (str,int,float,bool)):
            continue
        try:
            if not valid_fact(field,row,facts): continue
        except (ValueError,TypeError,KeyError): continue
        snapshot['prior_facts'].append({'scope':'template:'+tid,'field':field,'fact':{k:deepcopy(row[k]) for k in ('value','source','quote','source_turn_id')}})
    snapshot['prior_facts']=snapshot['prior_facts'][:MAX_FIELDS]
    return snapshot


def attach_active(context, snapshot, state):
    """Attach a bounded prior reference after API intake; never merge facts."""
    ctx=deepcopy(context or {});ctx.pop(KEY,None)
    if not isinstance(snapshot,dict) or snapshot.get('version')!=1:return ctx
    if (snapshot.get('consultation_id')!=state.get('consultation_id')
            or snapshot.get('source_turn_id')==state.get('turn_id')
            or state.get('phase')!='planning' or state.get('execution_plan') or state.get('scenario_state')
            or ctx.get('historical_advice_ref') or state.get('pending_input')
            or any(state.get(k) for k in ('basic_profile_changes','financial_profile_changes'))):return ctx
    if not _ids(snapshot.get('template_ids')):return ctx
    if not isinstance(snapshot.get('prior_facts'),list) or len(snapshot['prior_facts'])>MAX_FIELDS:return ctx
    ctx[KEY]=deepcopy(snapshot)
    return ctx


def active_snapshot(state):
    ctx=state.get('consultation_context') or {}; snap=ctx.get(KEY)
    if (not isinstance(snap,dict) or snap.get('version')!=1 or snap.get('consultation_id')!=state.get('consultation_id')
            or not snap.get('source_turn_id') or snap['source_turn_id']==state.get('turn_id')
            or not _ids(snap.get('template_ids'))):return None
    return snap


def decision_view(snapshot):
    """No raw profile, numeric facts, result bodies or historical advice text."""
    return {'template_ids':list(snapshot['template_ids']), 'objective':_text(snapshot.get('objective')),
            'scenarios':deepcopy(snapshot.get('scenarios') or [])[:3],
            'known_field_names':sorted({r['field'] for r in snapshot.get('prior_facts',[]) if isinstance(r,dict) and isinstance(r.get('field'),str)})[:MAX_FIELDS]}


def prior_rows(snapshot, request, relation, current, validator):
    """Only selected same-template scopes; no inherited values for new/branch routes.

    Return exact earlier State facts for Profile to explicitly confirm or replace.
    Never auto-seed them into current verified inputs.
    """
    from agent.supervisor.planning.semantic.composer import scope_fields
    if not snapshot or relation not in {'continue','revise','extend'} or snapshot.get('scenarios'):
        return {}
    allowed=scope_fields(request); rows={}
    for item in snapshot.get('prior_facts',[])[:MAX_FIELDS]:
        if not isinstance(item,dict): continue
        key=(item.get('scope'),item.get('field')); fact=item.get('fact')
        if (key not in allowed or key in current or key in rows or not isinstance(fact,dict)
                or not key[0].startswith('template:')
                or key[0].removeprefix('template:') not in snapshot['template_ids']
                or key[0].removeprefix('template:') not in request['template_ids']
                or key[0].removeprefix('template:') not in CARRY_SCOPES):continue
        if sum(1 for s,f in allowed if f==key[1] and s!='authenticated_profile')!=1:continue
        if (fact.get('source')!='user_reported' or not isinstance(fact.get('source_turn_id'),str)
                or not fact['source_turn_id'] or not isinstance(fact.get('quote'),str) or not fact['quote']):continue
        try:
            if validator is not None and validator.validate_value(key[1],fact.get('value'))!=fact.get('value'):continue
        except (ValueError,TypeError,KeyError):continue
        rows[key]=deepcopy(fact)
    return rows


def apply_followup_changes(snapshot, request, relation, source, text, *, validator=None):
    """Put values changed by this follow-up into the current turn's facts.

    Runs before Profile, so a replaced value can never be confirmed from the
    snapshot. Returns (source, held); held keys must be asked, not inherited.
    """
    from agent.supervisor.context.continuity.changes import followup_changes
    turn = source['turn_id']
    prior = prior_rows(snapshot, request, relation, {}, validator)
    if not prior:
        return source, frozenset()
    by_field = {field: (scope, field) for scope, field in prior}
    from agent.profile.followup_evidence import confirmed_change
    ignored = set()
    changed, held = followup_changes(text, set(by_field), ignored=ignored)
    if not changed and not held and not ignored:
        return source, frozenset()
    source = {**source, 'consultation_context': deepcopy(source.get('consultation_context') or {})}
    facts = source['consultation_context'].setdefault('facts', {})
    # Generic intake may already have picked up this number. Restore its owner
    # from the validated snapshot rather than reseeding the rejected quote.
    for field in ignored - held - changed.keys():
        facts[field] = deepcopy(prior[by_field[field]])
    for field, (value, quote) in changed.items():
        row = confirmed_change(field, value, quote, text, turn)
        if row is None:
            held.add(field)
        else:
            facts[field] = row
    for field in held:
        facts.pop(field, None)
    return source, frozenset(by_field[field] for field in held)


def _literal(value, quote, limit=200):
    return (isinstance(value, str) and 2 <= len(value.strip()) <= limit
            and value in quote and not _GENERIC.fullmatch(value.strip())
            and not _ORDINAL.search(value))


def explicit_targets(choice):
    """Only current user-quoted names, scoped to the selected work."""
    allowed = TARGET_DOMAINS.get(choice.template_id, frozenset())
    info = choice.info or {}
    if (choice.template_id == 'product_based_calculation' and not info.get('targets')
            and getattr(choice, 'reference', None) == ''
            and getattr(choice, 'constraints', None) in ((), [])):
        from agent.supervisor.engine.decision.selection_support import recover_product_calculation
        recovered = recover_product_calculation(choice.quote)
        if recovered:
            info = {**info, 'targets': recovered['targets']}
    result = []
    for raw in (info.get('targets') or [])[:3]:
        if not isinstance(raw, dict):
            continue
        domain, name = raw.get('domain'), raw.get('name')
        if domain not in allowed or not _literal(name, choice.quote):
            continue
        row = {'kind': domain + '_name', 'name': name.strip()}
        institution = raw.get('institution_name')
        if institution:
            if domain != 'product' or not _literal(institution, choice.quote):
                continue
            row['institution_name'] = institution.strip()
        if row not in result:
            result.append(row)
    return result


def _prior_candidates(observation, advice_ref, domain):
    result = (observation or {}).get('result') or {}
    if (result.get('advice_ref') != advice_ref
            or result.get('status') not in {'found', 'no_scenarios'}):
        return []
    prefix = domain + ':'
    rows = []
    for card in result.get('historical_candidates') or []:
        if not isinstance(card, dict) or card.get('agent') != domain:
            continue
        ref = card.get('ref')
        if (not isinstance(ref, str) or not ref.startswith(prefix)
                or not ref[len(prefix):].strip() or len(ref) > 200):
            continue
        row = {'kind': domain + '_id', 'id': ref}
        if row not in rows:
            rows.append(row)
    return rows


def resolve_template_context(selection, source, work, *, prior_port=None, allow_reads=False):
    """Resolve recipe targets from the current message or authenticated session.

    The existing snapshot has no guaranteed UI ordinal contract. Never infer
    'second' from the stored list order, and never copy rates or benefits.
    Multiple/ordinal/unavailable candidates must be clarified or handled by
    the existing verified reference path. No long-term memory lookup here.
    """
    from agent.supervisor.services.advice import prior_advice_observation

    choices = [s for s in selection.route.selections if s.template_id in CONTEXTUAL_TEMPLATES]
    if not choices:
        return {}
    active = active_snapshot(source)
    advice_ref = (active or {}).get('advice_ref')
    memory = source.get('memory') or {}
    work_memory = (work.get('source') or {}).get('memory') or {}
    access_denied = (memory.get('retrieval_status') == 'access_denied'
                     or work_memory.get('retrieval_status') == 'access_denied'
                     or any(isinstance(o.get('result'), dict)
                            and (o['result'].get('retrieval_status') == 'access_denied'
                                 or (o.get('name') == 'prior_advice_snapshot'
                                     and o['result'].get('status') == 'access_denied'))
                            for o in work.get('observations', []) if isinstance(o, dict)))
    can_read_prior = bool(allow_reads and not selection.route.memory_opt_out
                          and not access_denied and advice_ref
                          and memory.get('last_advice_ref') == advice_ref)
    observation = None
    attempted = False
    output = {}
    for choice in choices:
        tid = choice.template_id
        targets = explicit_targets(choice)
        domain = ('policy' if tid == 'policy_benefit_projection' else 'product')
        named = any(t['kind'].startswith(domain + '_') for t in targets)
        prior = tid in TARGET_DOMAINS and not named and bool(_PRIOR.search(choice.quote))
        status = 'explicit' if named else ('reference_required' if prior else 'unspecified')
        if prior and can_read_prior:
            if not attempted:
                attempted = True
                observation = next((o for o in work.get('observations', [])
                                    if o.get('name') == 'prior_advice_snapshot'
                                    and o.get('result', {}).get('advice_ref') == advice_ref), None)
                if observation is None and prior_port is not None:
                    observation = prior_advice_observation(source, prior_port)
                    if observation is not None:
                        work.setdefault('observations', []).append(observation)
            rows = _prior_candidates(observation, advice_ref, domain)
            if (len(rows) == 1 and _SINGULAR_PRIOR.search(choice.quote)
                    and not _ORDINAL.search(choice.quote)
                    and not _AMBIGUOUS_PRIOR.search(choice.quote)):
                targets.extend(rows)
                status = 'verified_prior_identity'
            elif rows:
                status = 'ambiguous_prior_identity'
        # An explicit request for a recommendation is encoded by the selector
        # in existing info.product_types (only for this capacity template).
        # No new response-schema fields or keyword-based routing.
        recommend = (tid == 'savings_capacity_planning'
                     and 'savings' in ((choice.info or {}).get('product_types') or []))
        output[choice.scope] = {'targets': targets, 'target_status': status,
                                'recommend_savings': recommend}
    return output


def context_for_choice(choice, selection):
    context = (getattr(selection, 'template_context', None) or {}).get(choice.scope)
    if context is not None:
        return context
    return {'targets': explicit_targets(choice),
            'target_status': 'reference_required' if _PRIOR.search(choice.quote) else 'unspecified',
            'recommend_savings': choice.template_id == 'savings_capacity_planning'
            and 'savings' in ((choice.info or {}).get('product_types') or [])}


def has_prior_target_reference(question):
    return bool(_PRIOR.search(question))


def known_rows(prior):
    return [{'scope':s,'field':f,'value':deepcopy(row['value']),
             'source':'validated_session','source_ref':row['source_turn_id']}
            for (s,f),row in prior.items()]
