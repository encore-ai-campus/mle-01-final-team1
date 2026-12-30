"""Versioned wire contract for the proposed integrated Profile/Memory Agent.

The internal resolver remains usable by the old preview and resolve_context port.
Only the authenticated server supplies the callable and its storage permissions.
No supervisor-side database write or inferred consent.
"""
from copy import deepcopy
from uuid import uuid4
from agent.supervisor.engine.semantic_contracts import ContractError
from agent.supervisor.planning.semantic.composer import scope_fields, is_profile_field
from agent.supervisor.context.profile.resolver import validate_response
from agent.consultation.context_hints import build_context_hints

VERSION = 'profile.prepare_context.v1'


def prepare_request(request, *, latest_user_message='', validated_answers=(), known_information=()):
    """Do not flatten scope: the same field can belong to two different tasks."""
    memory = request['memory']
    latest = latest_user_message or request['user_query']
    return {
        'contract_version': VERSION,
        'operation': 'prepare_context',
        'request_id': request['request_id'],
        'consultation_id': request['consultation_id'],
        'turn_id': request['turn_id'],
        'template_ids': list(request['template_ids']),
        'consultation_purpose': ' / '.join(o['objective'] for o in request['objectives']),
        'objectives': deepcopy(request['objectives']),
        'user_query': request['user_query'],
        'latest_user_message': latest,
        'context_hints': build_context_hints(latest),
        'required_fields': deepcopy(request['required_information']),
        'optional_fields': deepcopy(request['optional_information']),
        'conditional_fields': deepcopy(request['conditional_information']),
        'memory_required': memory['policy'] == 'required',
        'memory_policy': memory['policy'],
        'memory_purpose': ' / '.join(dict.fromkeys(p for m in memory['scopes'] for p in m['purpose'])) or None,
        'memory_scopes': [{**deepcopy(m), **({'include_reference_targets': True}
                           if m['policy'] == 'required' and m.get('reference') and m['allow_long_term'] else {})}
                          for m in memory['scopes']],
        'allow_long_term_memory': memory['policy'] != 'none' and memory['allow_long_term'],
        'allow_user_question': request['allow_user_question'],
        'known_information': deepcopy(list(known_information)),
        'validated_answers': deepcopy(list(validated_answers)),
        # Storage policy is intentionally absent: the server-bound Profile agent
        # enforces its own verified consent, field policy and transaction rules.
    }


def _common_term(request, latest, quote):
    from agent.profile.scoped_consultation_adapter import shared_term
    return bool(quote and shared_term(latest, request.get('objectives', [])) == quote)


def numeric_source_span(request, row, latest):
    """Validate literal task inputs against the correct turn and objective."""
    from agent.consultation.amounts import parse_money, parse_months, scoped_numeric_span
    field, scope, quote = row['field'], row['scope'], row.get('quote', '')
    from agent.consultation.reference_budget import (
        budget_source_span, budget_value, estimate_value, single_savings_objective,
    )
    if scope.startswith("template:") and estimate_value(quote) is not None:
        objectives = request.get("objectives", [])
        if (budget_value(scope, field, quote) != row["value"]
                or row["source_ref"] != request["turn_id"]
                or not single_savings_objective(objectives, latest)):
            raise ContractError("CURRENT_FACT_PROVENANCE_REQUIRED")
        span = budget_source_span(latest, objectives[0]["quote"], quote, selected=row.get("source_span"))
        if not span or ("source_span" in row and row["source_span"] is None):
            raise ContractError("CURRENT_FACT_PROVENANCE_REQUIRED")
        return span
    if not scope.startswith('template:') or not quote:
        return None
    parser = parse_money if field.endswith('_krw') else parse_months if field.endswith('_months') else None
    if parser is None or parser(quote) is None:
        return None  # Other typed answers keep their existing contract.
    objectives = [o.get('quote') for o in request.get('objectives', []) if o['scope'] == scope]
    objective = objectives[0] if len(objectives) == 1 and objectives[0] and objectives[0] in latest else None
    if field == 'term_months' and objective and _common_term(request, latest, quote):
        objective = latest
    selected = row.get('source_span')
    if 'source_span' in row and (not objective or selected is None):
        raise ContractError('CURRENT_FACT_PROVENANCE_REQUIRED')
    span = scoped_numeric_span(latest, quote, objective, selected=selected)
    if not span or row['source_ref'] != request['turn_id'] or parser(quote) != row['value']:
        raise ContractError('CURRENT_FACT_PROVENANCE_REQUIRED')
    return span


def decode_response(request, raw, compiler, *, seed=None, latest_user_message='', validated_answers=(), prior_information=None):
    """Translate the scoped prepare_context wire response into the internal contract.

    A DB commit receipt may supersede a loaded profile value only in its own field.
    New consultation values need a current exact quote or an already validated answer.
    The authenticated Profile service is responsible for semantic extraction accuracy.
    """
    keys = {'contract_version','request_id','consultation_id','turn_id','status',
            'resolved_information','missing_information','memory_context','pending_questions','profile_updates'}
    if not isinstance(raw, dict) or set(raw) != keys:
        raise ContractError('PREPARE_CONTEXT_RESPONSE_SCHEMA')
    if raw['contract_version'] != VERSION or any(raw[k] != request[k] for k in ('request_id','consultation_id','turn_id')):
        raise ContractError('PREPARE_CONTEXT_ID_MISMATCH')
    statuses = {'ready':'ready', 'ready_with_gaps':'ready_with_gaps',
                'waiting_for_user':'needs_user_input','failed':'context_unavailable'}
    if raw['status'] not in statuses:
        raise ContractError('PREPARE_CONTEXT_STATUS')
    if not isinstance(raw['profile_updates'], list) or len(raw['profile_updates']) > 64:
        raise ContractError('PROFILE_UPDATE_RECEIPTS')
    allowed = scope_fields(request)
    prior = deepcopy(seed or {})
    # Previous-turn hints are NOT immutable current seed. Reuse requires explicit
    # authenticated Profile confirmation of the exact old value and source turn.
    historical = prior_information or {}
    reused = set()
    receipts = {}
    save_receipts = {}
    for row in raw['profile_updates']:
        if (not isinstance(row,dict) or set(row) != {'field','value','status','source_ref'}
                or row['status'] not in {'saved','updated','unchanged','failed','not_saved'}
                or not isinstance(row['source_ref'],str) or not row['source_ref'].strip()
                or not isinstance(row['field'],str) or not is_profile_field(row['field'])):
            raise ContractError('PROFILE_UPDATE_RECEIPT')
        key=('authenticated_profile',row['field'])
        if key in receipts or key in save_receipts:
            raise ContractError('UNREQUESTED_PROFILE_UPDATE')
        value=compiler.validate_value(row['field'],row['value'])
        if value is None: raise ContractError('NULL_PROFILE_UPDATE')

        receipt = {**row, 'value': value}
        if (row['status'] in {'saved', 'updated'}
                and row['source_ref'].startswith('auto_profile_')):
            save_receipts[key] = receipt
            if key not in allowed:
                continue
        elif key not in allowed:
            raise ContractError('UNREQUESTED_PROFILE_UPDATE')

        receipts[key] = receipt
    if not isinstance(raw['resolved_information'],list):
        raise ContractError('RESOLVED_SCHEMA')
    quotes={}
    source_spans={}
    accepted=[]
    commits={}
    overlays={}
    approved_answers={(a['scope'],a['field']):a['value'] for a in validated_answers}
    latest=latest_user_message or request['user_query']
    for row in raw['resolved_information']:
        if not isinstance(row,dict) or set(row)-{'scope','field','value','source','source_ref','quote','source_span'}:
            raise ContractError('RESOLVED_SCHEMA')
        if not {'scope','field','value','source','source_ref'} <= set(row):
            raise ContractError('RESOLVED_SCHEMA')
        key=(row['scope'],row['field'])
        if key not in allowed: raise ContractError('UNREQUESTED_OR_DUPLICATE_FACT')
        source=row['source']; value=compiler.validate_value(row['field'],row['value'])
        if value is None: raise ContractError('NULL_IS_NOT_RESOLVED')
        q=row.get('quote','')
        if not isinstance(q,str) or len(q)>500: raise ContractError('SOURCE_QUOTE')
        if 'source_span' in row and source != 'current_message':
            raise ContractError('CURRENT_FACT_PROVENANCE_REQUIRED')
        if source == 'current_message':
            span = numeric_source_span(request, row, latest)
            if 'source_span' in row and not span:
                raise ContractError('CURRENT_FACT_PROVENANCE_REQUIRED')
            if span and span in source_spans.values() and not (
                row['field'] == 'term_months' and _common_term(request, latest, q)
            ):
                raise ContractError('CURRENT_FACT_PROVENANCE_REQUIRED')
            if span:
                source_spans[key] = span
        old=prior.get(key)
        # A known user answer may not be rewritten by the Profile service.
        if key in approved_answers and approved_answers[key] != value:
            raise ContractError('CONFLICT_WITH_SERVER_VALIDATED_INPUT')
        receipt=receipts.get(key)
        if source=='authenticated_profile':
            if key[0]!='authenticated_profile':
                raise ContractError('PROFILE_SCOPE_MISMATCH')
            if receipt and receipt['status'] in {'saved','updated','unchanged'}:
                if receipt['value'] != value: raise ContractError('PROFILE_UPDATE_VALUE_MISMATCH')
                if old and old['value']!=value and receipt['status']=='unchanged':
                    raise ContractError('PROFILE_UPDATE_VALUE_MISMATCH')
                if receipt['status'] in {'saved','updated'}:
                    commits[row['field']]=deepcopy(value)
                    prior.pop(key,None)
            elif old and old['value']!=value:
                raise ContractError('UNCONFIRMED_PROFILE_OVERWRITE')
        elif source in {'current_message','user_confirmation'}:
            if old and old['value']==value:
                pass
            elif source=='user_confirmation' and key in approved_answers:
                pass
            elif source=='current_message' and q.strip() and q in latest and row['source_ref']==request['turn_id']:
                pass
            else:
                raise ContractError('CURRENT_FACT_PROVENANCE_REQUIRED')
            if key[0]=='authenticated_profile':
                # This is a consultation-only overlay, not a DB snapshot.
                overlays[row['field']]=deepcopy(value)
                prior.pop(key,None)
        elif source=='validated_session' and not old and key in historical:
            earlier=historical[key]
            if earlier.get('value')!=value or row['source_ref']!=earlier.get('source_turn_id'):
                raise ContractError('UNVERIFIED_PRIOR_SESSION_FACT')
            reused.add(key)
        elif not old or old['value']!=value:
            raise ContractError('UNVERIFIED_SESSION_OR_DERIVED_FACT')
        if q: quotes[key]=q
        accepted.append({k:deepcopy(row[k]) for k in ('scope','field','value','source','source_ref')})
    for key, receipt in receipts.items():
        if key in save_receipts:
            matching = [r for r in accepted
                        if (r['scope'], r['field']) == key
                        and r['source'] == 'authenticated_profile']
            if matching and any(r['value'] != receipt['value'] for r in matching):
                raise ContractError('PROFILE_UPDATE_VALUE_MISMATCH')
            continue
        if receipt['status'] in {'saved','updated','unchanged'} and not any(
                (r['scope'],r['field'])==key and r['source']=='authenticated_profile' and r['value']==receipt['value'] for r in accepted):
            raise ContractError('PROFILE_UPDATE_WITHOUT_SNAPSHOT')
    if not isinstance(raw['pending_questions'], list): raise ContractError('QUESTION_SCHEMA')
    # Questions are drafts from Profile; the server owns native IDs and answers.
    questions=[]
    for q in raw['pending_questions']:
        if not isinstance(q,dict) or set(q)-{'id','scope','fields','question'}:
            raise ContractError('QUESTION_SCHEMA')
        questions.append({**q,'id':'ask_'+uuid4().hex[:16]})
    normalized={'contract_version':request['contract_version'],'request_id':request['request_id'],
                'consultation_id':request['consultation_id'],'status':statuses[raw['status']],
                'resolved_information':accepted,'missing_information':deepcopy(raw['missing_information']),
                'memory_context':deepcopy(raw['memory_context']),'pending_questions':questions}
    ctx=validate_response(request, normalized, compiler, seed=prior)
    # Restrict the new wire to historical context only. Legacy user_preference
    # records are retained by the old service, but not used for new ranking.
    for m in ctx['memory'].values():
        for item in m['items']:
            if item['memory_type'] not in {'consultation_summary','recommendation','user_decision'} or item['usage']=='preference_only':
                raise ContractError('MEMORY_NOT_HISTORICAL_CONTEXT')
    ctx['source_quotes']=quotes
    ctx['source_spans']=source_spans
    ctx['reused_session_facts']={key:deepcopy(historical[key]) for key in reused}
    ctx['profile_updates']=commits
    ctx['profile_save_receipts']=deepcopy(list(save_receipts.values()))
    ctx['profile_overlays']=overlays
    return ctx
