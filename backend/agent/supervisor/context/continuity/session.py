"""Small server-owned snapshot. Never restores a plan, DB profile or old agent output.

The existing authenticated session owns lifetime and access. The snapshot is
only a reference for classification and Profile validation, not an execution
input or a second memory store.
"""
from copy import deepcopy

KEY = 'active_consultation_v1'
MAX_TEMPLATES = 4
MAX_FIELDS = 24
# Only one unbranched monetary scope can be carried by the existing dispatcher.
CARRY_SCOPES = {'saving_recommendation', 'deposit_allocation'}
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
            or not plan.get('tasks') or result.get('phase') in {'waiting_for_user','failed'}
            or any(q.get('status')=='pending' for q in result.get('pending_input') or [])):
        return None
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
            if validator.validate_value(key[1],fact.get('value'))!=fact.get('value'):continue
        except (ValueError,TypeError,KeyError):continue
        rows[key]=deepcopy(fact)
    return rows


def known_rows(prior):
    return [{'scope':s,'field':f,'value':deepcopy(row['value']),
             'source':'validated_session','source_ref':row['source_turn_id']}
            for (s,f),row in prior.items()]
