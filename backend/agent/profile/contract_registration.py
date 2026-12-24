"""Owner-scoped optional contract proposals; no write during ordinary advice.
Existing approval service owns the actual record merge and atomic version update.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import date
from hashlib import sha256
import json
import re
from uuid import UUID, uuid5, NAMESPACE_URL

FIELDS={'holdings':('holding_id','holding','product_name'),
        'liabilities':('liability_id','liability','product_name'),
        'policy_benefits':('enrollment_id','enrollment','policy_name')}
KIND={'savings':'holdings','deposit':'holdings','loan':'liabilities','policy':'policy_benefits'}
SOURCE_ID=re.compile(r'^suggestion_[0-9a-f]{32}$')


def _hash(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _name(value):
    from agent.contracts.retrieval import normal_name
    return normal_name(value)


def _public_name(value):
    return isinstance(value,str) and 2<=len(value)<=80 and bool(re.fullmatch(r'[가-힣A-Za-z0-9 .·()\-]+',value)) and not re.search(r'\d{5,}|계좌\s*번호|주민\s*번호',value)


def _same_or_unresolved(record, value, field):
    """Conservative duplicate guard. A same product may have multiple accounts;
    that case requires explicit management, not automatic create/merge."""
    _,_,key=FIELDS[field]
    name=_name(record.get(key)); target=_name(value.get(key))
    ref_key='policy_ref' if field=='policy_benefits' else 'product_ref'
    if value.get(ref_key) and value.get(ref_key)==record.get(ref_key): return True
    if not name: return True  # an unnamed existing record cannot be ruled out
    return bool(name==target or (name and target and (name in target or target in name)))


def _status_quote(kind,question):
    from agent.consultation.reported_contracts import current_status_quote
    return current_status_quote(kind,question)


def saved_collection(snapshot, field):
    """(records, version) of a successfully read collection, or None if unverified.

    A first contract may start from a collection that was never saved: a NULL
    column keeps the row version, and an absent row has version None. A failed
    or partial read is neither. Nothing here rewrites NULL for other readers.
    """
    if not isinstance(snapshot,dict):return None
    if 'financial_profile' not in snapshot:return [],None
    row=snapshot['financial_profile']
    if not isinstance(row,dict) or field not in row or type(row.get('version')) is not int or row['version']<1:return None
    records=[] if row[field] is None else row[field]
    if not isinstance(records,list) or any(not isinstance(r,dict) for r in records):return None
    return records,row['version']


def proposal_draft(result,question,*,reextract=None):
    """Re-extract the exact current utterance, never accept a model-made draft.
    One named, ongoing, non-ambiguous contract, already inspected by Phase 2.
    No automatic update of a merely possible match.
    `reextract` is the server parser that produced the report (default: intake).
    """
    if reextract is None:
        from agent.supervisor.tools.contract_intake import extract_report as reextract
    ctx=result.get('consultation_context') or {}; intake=ctx.get('reported_contracts_v2') or {}; turn=result.get('turn_id')
    if not isinstance(question,str) or not turn or intake.get('source_turn_id')!=turn or intake.get('source_digest')!=sha256(question.encode()).hexdigest(): return None
    if any(result.get(k) for k in ('basic_profile_changes','financial_profile_changes')): return None
    if re.search(r'해지했|해지\s*완료|만기\s*해지|상환\s*완료|수혜\s*종료|등록\s*(?:하지\s*말|안\s*할)|저장\s*(?:하지\s*말|안\s*할)|다른\s*사람',question): return None
    records=intake.get('records') or []
    if len(records)!=1 or not isinstance(records[0],dict):return None
    report=records[0]; fresh=reextract(question,turn,ctx.get('scoped_registry'))
    if not fresh or any(fresh.get(k)!=report.get(k) for k in ('reported_contract_ref','reported_name','reported_institution','product_type','fields','source_turn_id','reported_status')):return None
    match=report.get('profile_match') or {}
    # 'missing' is a successful read of a never-saved collection. make_suggestion
    # still checks the authoritative snapshot before anything is proposed.
    if (match.get('status'),match.get('field_status')) not in (('no_matching_loaded_record','available'),('unavailable','missing')): return None
    kind=fresh['product_type']; field=KIND.get(kind); name=fresh.get('reported_name'); institution=fresh.get('reported_institution')
    if not field or not _public_name(name) or name not in question: return None
    status_quote=_status_quote(kind,question)
    if not status_quote:return None
    _,_,name_key=FIELDS[field]
    value={name_key:name,'status':'receiving' if kind=='policy' else 'active'}
    sources={name_key:{'source':'user_reported','turn_id':turn,'quote':name},
             'status':{'source':'user_reported','turn_id':turn,'quote':status_quote}}
    if kind in ('savings','deposit'):
        value['product_type']=kind;sources['product_type']={'source':'user_reported','turn_id':turn,'quote':name}
    if kind=='loan':
        # Only explicit subtype, not the product's current catalogue classification.
        types={'전세':'rent_loan','신용':'credit_loan','주택담보':'mortgage'}
        matches=[(label,code) for label,code in types.items() if label in name]
        if len(matches)!=1:return None
        label,code=matches[0];value['liability_type']=code;sources['liability_type']={'source':'user_reported','turn_id':turn,'quote':label}
    if institution and kind!='policy' and _public_name(institution) and institution in question:
        value['institution_name']=institution;sources['institution_name']={'source':'user_reported','turn_id':turn,'quote':institution}
    allowed={'savings':{'monthly_contribution_krw','principal_krw','annual_rate_pct','opened_at','maturity_date'},'deposit':{'principal_krw','annual_rate_pct','opened_at','maturity_date'},
             'loan':{'original_principal_krw','balance_krw','annual_rate_pct','monthly_payment_krw','opened_at','maturity_date'},'policy':{'amount_krw'}}[kind]
    for key,fact in fresh.get('fields',{}).items():
        if key not in allowed or not isinstance(fact,dict) or fact.get('source')!='user_reported' or fact.get('source_turn_id')!=turn:continue
        q=fact.get('quote');v=fact.get('value')
        if not isinstance(q,str) or not q or q not in question:continue
        if key.endswith('_krw') and (type(v) is not int or not 0<=v<=10**15):continue
        if key=='annual_rate_pct' and (type(v) not in (int,float) or not 0<=v<=100):continue
        if key in ('opened_at','maturity_date'):
            try:
                if date.fromisoformat(v).isoformat()!=v:continue
            except (TypeError,ValueError):continue
        value[key]=v;sources[key]={'source':'user_reported','turn_id':turn,'quote':q}
    # Public identity is a hint only; never copy current catalogue rates or dates.
    public=report.get('public_reference') or {}; domain='policy' if kind=='policy' else 'product'
    entity=public.get('entity_ref') or {}; fact_name=domain+'_name'
    facts=[f for f in public.get('facts',[]) if isinstance(f,dict) and f.get('field')==fact_name and f.get('status')=='verified' and f.get('entity_ref')==entity and f.get('source_kind') in ('catalog','policy_record') and isinstance(f.get('evidence_ref'),str)]
    ref_key=domain+'_ref'
    if (public.get('status')=='matched' and entity.get('kind')==domain+'_id' and isinstance(entity.get('id'),str) and entity['id']
            and len(facts)==1 and _name(facts[0].get('value'))==_name(name)
            and (not institution or _name(facts[0].get('institution_name'))==_name(institution))):
        value[ref_key]=entity['id'];sources[ref_key]={'source':'catalog_identity_hint','evidence_ref':facts[0]['evidence_ref'],'as_of':public.get('as_of')}
    return {'field':field,'operation':'create','proposed_value':value,'field_source_refs':sources,'reported_contract_ref':fresh['reported_contract_ref'],
            'catalog_link_status':'matched_public_identity' if ref_key in value else 'unlinked', 'source_turn_id':turn}


def make_suggestion(draft, snapshot, consultation_id, *, validate=None):
    """Seal the version at proposal creation. An unverified collection is not empty.

    Without a profile row, approval creates it (`initial_profile`). The sealed
    version is then 1, as for every existing initial profile request.
    """
    if not isinstance(draft,dict) or draft.get('operation')!='create' or draft.get('field') not in FIELDS:return None
    field=draft['field']; value=draft['proposed_value']; saved=saved_collection(snapshot,field)
    if saved is None:return None
    records,version=saved
    if any(_same_or_unresolved(r,value,field) for r in records):return None
    id_key,prefix,_=FIELDS[field]
    if id_key in value or set(value)!=set(draft.get('field_source_refs') or {}):return None
    if validate is None:
        from agent.supervisor.tools.profile_fields import validate_profile as validate
    validate('financial_profile',{field:records})
    validate('financial_profile',{field:[{**value,id_key:prefix+'_validation_only'}]})
    ref='suggestion_'+_hash([consultation_id,draft['source_turn_id'],draft['reported_contract_ref'],field,value,version])[:32]
    return {**deepcopy(draft),'suggestion_ref':ref,'change_id':ref,'record_type':field,'match_status':'new_record','status':'suggested',
            'expected_version':1 if version is None else version,**({'initial_profile':True} if version is None else {}),'requires_user_confirmation':True,'blocking':False,
            'verification':'user_reported_not_institution_verified','missing_fields':[k for k in ({'holdings':('opened_at','maturity_date','annual_rate_pct','balance_krw'), 'liabilities':('opened_at','maturity_date','balance_krw','annual_rate_pct'), 'policy_benefits':('amount_krw','start_date','end_date')}[field]) if k not in value]}


def _prepare_payload(user_id,suggestion):
    """Server-only create/update adapter. No browser-supplied fields or version."""
    if not isinstance(user_id,UUID) or not isinstance(suggestion,dict):raise ValueError('INVALID_SUGGESTION')
    field=suggestion.get('field'); op=suggestion.get('operation'); version=suggestion.get('expected_version'); ref=suggestion.get('suggestion_ref'); value=suggestion.get('proposed_value')
    if field not in FIELDS or op not in ('create','update') or type(version) is not int or version<1 or not isinstance(ref,str) or not SOURCE_ID.fullmatch(ref) or not isinstance(value,dict) or suggestion.get('status')!='suggested':raise ValueError('INVALID_SUGGESTION')
    if suggestion.get('initial_profile',False) is not False and (suggestion['initial_profile'] is not True or op!='create' or version!=1):raise ValueError('INVALID_SUGGESTION')
    id_key,prefix,_=FIELDS[field]; proposed=deepcopy(value)
    sources=suggestion.get('field_source_refs')
    if not isinstance(sources,dict) or set(sources)!=set(proposed):raise ValueError('FIELD_PROVENANCE_REQUIRED')
    for key,source in sources.items():
        if not isinstance(source,dict):raise ValueError('FIELD_PROVENANCE_REQUIRED')
        kind=source.get('source')
        if key==id_key and op=='update':
            if kind!='authenticated_profile':raise ValueError('RECORD_ID_PROVENANCE_REQUIRED')
        elif kind=='catalog_identity_hint' and key in ('product_ref','policy_ref'):
            if not isinstance(source.get('evidence_ref'),str) or not source['evidence_ref']:raise ValueError('FIELD_PROVENANCE_REQUIRED')
        elif kind!='user_reported' or not isinstance(source.get('quote'),str) or not source['quote'] or not source.get('turn_id'):
            raise ValueError('FIELD_PROVENANCE_REQUIRED')
    if op=='create':
        if id_key in proposed:raise ValueError('SERVER_ID_REQUIRED')
        proposed[id_key]=prefix+'_'+uuid5(NAMESPACE_URL,'finpath:'+str(user_id)+':'+ref).hex
    elif not isinstance(proposed.get(id_key),str) or not proposed[id_key] or len(proposed)==1:raise ValueError('EXPLICIT_RECORD_ID_REQUIRED')
    if 'contract_snapshot_ref' in proposed:raise ValueError('INSTITUTION_VERIFICATION_NOT_PROVIDED')
    return field,op,version,ref,proposed


def _same_request(row,field,op,version,proposed):
    return (row['domain']=='financial' and row['field_name']==field and row['operation']==op and row['expected_version']==version and row['proposed_value']==proposed)


def register_contract_suggestion(user_id,suggestion):
    """Register exactly one pending change using existing owner/source unique index.
    Replays are checked BEFORE live version checks. Lock profile row before create
    to prevent concurrent duplicate registration, and validate the record merge.
    Existing service applies the actual change on explicit approval only.
    Without a profile row, this registers the existing initial profile request,
    whose approval inserts the row and refuses to touch one created meanwhile.
    """
    from sqlalchemy import select
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from agent.profile.profile_approval_service import change_requests, financial_profiles, SessionLocal
    from agent.profile.profile_change_policy import merge_holding_records,merge_liability_records,merge_policy_benefit_records
    from agent.supervisor.tools.profile_fields import validate_profile
    field,op,version,source,proposed=_prepare_payload(user_id,suggestion)
    merge={'holdings':merge_holding_records,'liabilities':merge_liability_records,'policy_benefits':merge_policy_benefit_records}[field]
    change_id=uuid5(NAMESPACE_URL,'finpath:change:'+str(user_id)+':'+source)
    record=proposed; initial=suggestion.get('initial_profile') is True
    if initial:proposed,source=[record],f'initial:{change_id}'
    def find(db):
        return db.execute(select(change_requests()).where(change_requests().c.user_id==user_id,change_requests().c.source_change_id==source)).mappings().one_or_none()
    def answer(row):
        if not _same_request(row,field,op,version,proposed):raise ValueError('SUGGESTION_PAYLOAD_CONFLICT')
        return {'change_id':str(row['change_id']),'status':row['status'],'expected_version':version,'field':field,'operation':op}
    with SessionLocal.begin() as db:
        previous=find(db)
        if previous is not None:return answer(previous)
        current=db.execute(select(financial_profiles().c.version,financial_profiles().c[field]).where(financial_profiles().c.user_id==user_id).with_for_update()).mappings().one_or_none()
        # A simultaneous first registration may have committed while waiting on the lock.
        previous=find(db)
        if previous is not None:return answer(previous)
        if (current is not None) if initial else (current is None or current['version']!=version):raise ValueError('PROFILE_VERSION_CONFLICT')
        records=None if initial else current[field]
        if records is None and op=='create':records=[]  # never saved: this is the first record
        if not isinstance(records,list):raise ValueError('CONTRACT_COLLECTION_UNAVAILABLE')
        if op=='create' and any(_same_or_unresolved(r,record,field) for r in records):raise ValueError('CONTRACT_DUPLICATE_OR_AMBIGUOUS')
        merged=merge(records,record,operation=op)  # also proves update record belongs to authenticated user
        validate_profile('financial_profile',{field:merged})
        stmt=pg_insert(change_requests()).values(change_id=change_id,user_id=user_id,domain='financial',field_name=field,operation=op,proposed_value=proposed,expected_version=version,source_change_id=source,status='pending').on_conflict_do_nothing(index_elements=[change_requests().c.user_id,change_requests().c.source_change_id],index_where=change_requests().c.source_change_id.is_not(None))
        db.execute(stmt)
        row=find(db)
        if row is None:raise ValueError('CHANGE_REGISTRATION_FAILED')
        return answer(row)
