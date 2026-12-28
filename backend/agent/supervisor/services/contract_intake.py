"""Read-only intake of explicit existing contracts. Never a registration or transaction.

The public reference identifies a catalogue record, not an account or entitlement.
Profile observations are acquired through the existing authenticated read port.
"""
from __future__ import annotations
from copy import deepcopy
from hashlib import sha256
import re
from agent.contracts.retrieval import normal_name
from agent.consultation.reported_contracts import split_clauses, state_blocked, existing_contract_text, new_savings_text, _ACTUAL as _SHARED_ACTUAL
from agent.consultation.scope import MONEY, SYNTHETIC, _money, _ref, extract_registry

COLLECTIONS={'savings':('holdings','holding_id','product'), 'deposit':('holdings','holding_id','product'),
             'loan':('liabilities','liability_id','product'), 'policy':('policy_benefits','enrollment_id','policy')}
FIELDS={'product':['institution_name','rate_options','additional_note'],
        'policy':['application_status','application_period','benefits']}
# Narrow literal suffixes; an unknown product family is left to the ordinary planner.
NAME=r'(?:[가-힣A-Za-z0-9][가-힣A-Za-z0-9 .·()\-]{0,45}?)?(?:적금|예금|대출|저축계좌|도약계좌|희망계좌|통장|지원금|지원사업|지원정책)'
# One definition of an actual (current) statement, shared with the registry intake.
ACTUAL='(?:'+_SHARED_ACTUAL.pattern+')'
WISH=r'가입\s*(?:예정|하려|할\s*(?:예정|까|생각)|고민|하고\s*싶|가능)|받(?:을\s*(?:예정|까)|고\s*싶)|신청\s*(?:예정|할|하려)'
HYPOTHETICAL=r'만약|가정|예를\s*들|가입했다면|가입했을\s*때|가입했을\s*경우|받았다면|받았을\s*경우|(?:친구|부모님|가족|동생|형제|남편|아내|지인|동료|다른\s*사람)(?:이|가|은|는|의)\s*|가입\s*여부|가입했는지|가입했나요|가입했을까|받았는지|(?:가입|수령|납입|받)[가-힣\s]{0,8}(?:않았|안\s*했|못\s*했)|정정|아니라|말고|취소'
UNCERTAIN=HYPOTHETICAL+'|'+WISH
GENERIC={'적금','예금','대출','정기적금','정기예금','전세대출','신용대출','통장','지원금','지원사업','지원정책','청년적금','청년정책'}


def _digest(text):return sha256(text.encode('utf-8')).hexdigest()


def _kind(name):
    if name.endswith('대출'):return 'loan'
    if name.endswith('적금'):return 'savings'
    if name.endswith('예금'):return 'deposit'
    if name.endswith(('저축계좌','도약계좌','희망계좌','통장','지원금','지원사업','지원정책')):return 'policy'
    return None


def _public_name(s):
    return bool(isinstance(s,str) and 2<=len(s)<=80 and re.fullmatch(r'[가-힣A-Za-z0-9 .·()\-]+',s)
                and not re.search(r'\d{5,}|@|https?://|계좌\s*번호|주민\s*번호',s,re.I))


def _trim_name(value):
    # Do not pass conversational clauses as public catalogue search strings.
    value=re.sub(r'^(?:(?:저는|제가|나는|현재는?|지금은?|이미|기존에|올해|작년에|예전에|또|그리고)\s+)+','',value.strip())
    # An explicit profile destination is not part of the product name.
    value=re.sub(r'^(?:(?:내|제|나의)\s+)?프로필(?:에|로)\s+', '', value).strip(' .')
    if re.search(r'\b(?:원|만원|개월|년째|월급|소득)\b|가입|납입|받았|고민|해지|추천|비교|신청',value):return None
    if not _public_name(value) or normal_name(value) in {normal_name(x) for x in GENERIC}:return None
    return value


def _field(value,quote,turn,unit):
    return {'value':value,'quote':quote,'source':'user_reported','source_turn_id':turn,'unit':unit}


def _extract_number(text,pattern,parser,turn,unit):
    found=[]
    for m in re.finditer(pattern,text):
        v=parser(m['v'])
        if v is not None:found.append((v,m['v']))
    return _field(*found[0],turn,unit) if found and len({a for a,_ in found})==1 else None


def _named(raw,kind):
    """(product name, institution) of one stated contract; the name may be absent."""
    name=_trim_name(raw);institution=None
    if name and kind!='policy':
        bank=re.fullmatch(r'(?P<bank>[가-힣A-Za-z0-9 ]{1,24}은행)\s+(?P<product>.+)',name)
        if bank and _public_name(bank['product']):institution=bank['bank'];name=bank['product']
    return name,institution


def _reported(kind,raw,name,institution,fields,turn_id,status='reported_existing'):
    # Do not infer balance, actual benefit amount, account ID or date.
    ref='reported_v2_'+_digest(str(turn_id)+'\0'+kind+'\0'+(name or raw))[:24]
    return {'reported_contract_ref':ref,'source':'user_reported','source_turn_id':turn_id,
            'product_type':kind,'reported_name':name,'reported_institution':institution,'fields':fields,'persist':False,
            'reported_status':status,'verification':'user_statement_only','classification':'provisional_lookup_hint'}


def _registry_fields(registry):
    h=registry.get('reported_holding') or {}; facts=registry.get('facts') or {}
    return {key:deepcopy(facts[ref]) for key,ref in h.get('fields',{}).items()
            if isinstance(facts.get(ref),dict) and facts[ref].get('source') in {'user_reported','derived'}}


def answered_report(name,registry,turn_id):
    """The savings contract the user named in answer to the server's own question.

    The question already fixed the product type and that it is a current contract,
    so only the name itself is checked; another product family is not accepted.
    """
    if not isinstance(name,str) or _kind(name.strip()) not in {None,'savings'}:return None
    raw=name.strip();name,institution=_named(raw,'savings')
    return _reported('savings',raw,name,institution,_registry_fields(registry),turn_id) if name else None


def extract_report(text,turn_id,registry=None):
    """One conservative, explicit report. Multiple or hypothetical clauses are not auto-linked."""
    if not isinstance(text,str) or not text.strip() or len(text)>6000 or text in SYNTHETIC:return None
    from agent.consultation.amounts import mask_kept_contract, without_exit_assumption
    actual=mask_kept_contract(without_exit_assumption(text))
    if state_blocked(actual) or re.search(HYPOTHETICAL,actual):return None
    if re.search(WISH,actual):
        # A wish to join one more saving says nothing about the current contract:
        # read only the part that states the contract, never the wished one.
        actual=existing_contract_text(actual) if new_savings_text(actual) else ''
        if not actual or re.search(WISH,actual):return None
    clauses=split_clauses(actual)
    matches=[]
    for clause in clauses:
        if not re.search(ACTUAL,clause):continue
        for m in re.finditer(rf'(?P<name>{NAME})\s*(?:에|을|를|은|는|이|가)?\s*(?P<tail>[^,;.!?]{{0,45}}?{ACTUAL})',clause):
            raw=m['name'].strip();kind=_kind(raw)
            if kind:matches.append((raw,kind,clause.strip()))
    if not matches:
        # Name and actual statement in different clauses of one existing statement
        # ("푸른 정기적금(2년 만기, 연 4.2%)에 매월 30만원 납입 중", "푸른 정기적금 월
        # 30만원, 24개월 계약, 12개월 납입"): accept exactly one named contract.
        old=existing_contract_text(text)
        if re.search(ACTUAL,old):
            named={}
            for m in re.finditer(rf'(?P<name>{NAME})',old):
                raw=m['name'].strip();kind=_kind(raw)
                if kind and _trim_name(raw):named.setdefault(normal_name(raw),(raw,kind,old.strip()))
            if len(named)==1:matches=list(named.values())
    if len(matches)!=1:return None
    raw,kind,clause=matches[0]
    name,institution=_named(raw,kind)
    if not name and normal_name(raw) not in {normal_name(x) for x in GENERIC}:return None
    # A generic benefit statement is not evidence of a named policy.
    if kind=='policy' and raw.endswith('통장') and not re.search(r'지원금|수혜|수령',clause):return None
    if kind=='policy' and not re.search(r'받(?:았|고\s*있)|수령|수혜|가입',clause):return None
    if kind=='loan' and not re.search(r'받(?:았|고\s*있)|이용\s*중',clause):return None
    fields={}
    # Same-clause future terms are not the existing contract terms.
    clause=existing_contract_text(clause)
    if kind=='savings':
        reg=registry if isinstance(registry,dict) and registry.get('source_digest')==_ref(text) else extract_registry(text,turn_id)
        fields.update(_registry_fields(reg))
        # If the term or elapsed months are absent, still retain an explicitly
        # labelled actual contribution, not a new-savings budget.
        if 'monthly_contribution_krw' not in fields:
            val=_extract_number(clause,rf'(?:매달|매월|월)\s*(?P<v>{MONEY})\s*(?:씩|을|를)?\s*(?:납입|넣|적립|붓)',_money,turn_id,'KRW/month')
            if val:fields['monthly_contribution_krw']=val
    if kind in {'savings','deposit','loan'}:
        rate_text=clause
        if not re.search(r'신규|새(?:로운)?\s*(?:적금|예금|대출)|갈아타|추천|후보',text):
            rate_text=' '.join([clause,*[c for c in clauses if c!=clause and re.match(r'^(?:(?:기존|현재)\s*)?(?:약정\s*금리|계약\s*금리|연\s*금리)',c)]])
        v=_extract_number(rate_text,r'(?:약정\s*금리|계약\s*금리|연\s*금리)\s*(?:는|가|:)?\s*(?P<v>\d{1,2}(?:\.\d+)?\s*%)',lambda s:float(s.rstrip('%').strip()),turn_id,'%/year')
        if v and 0<=v['value']<=100:fields['annual_rate_pct']=v
    if kind=='loan':
        v=_extract_number(clause,rf'(?P<v>{MONEY})\s*(?:을|를)?\s*받았',_money,turn_id,'KRW')
        if v:fields['original_principal_krw']=v
    if kind=='deposit':
        v=_extract_number(clause,rf'(?P<v>{MONEY})\s*(?:을|를)?\s*(?:예치했|넣어\s*둔|예치\s*중)',_money,turn_id,'KRW')
        if v:fields['principal_krw']=v
    return _reported(kind,raw,name,institution,fields,turn_id,
                     'receiving' if kind=='policy' and re.search(r'받|수령|수혜',clause) else 'reported_existing')


def profile_match(report,read):
    collection,id_key,domain=COLLECTIONS[report['product_type']];path='financial_profile.'+collection
    read=read if isinstance(read,dict) else {}
    status=(read.get('field_status') or {}).get(path,'not_loaded')
    rows=(read.get('profile') or {}).get('financial_profile',{}).get(collection)
    out={'field_status':status,'status':'unavailable','candidates':[],'baseline_ref':None}
    if status!='available' or not isinstance(rows,list):return out
    name=normal_name(report.get('reported_name'))
    if not name:out['status']='identity_unresolved';return out
    key=domain+'_name'
    matches=[r for r in rows if isinstance(r,dict) and isinstance(r.get(id_key),str) and normal_name(r.get(key))==name and (not report.get('reported_institution') or normal_name(r.get('institution_name'))==normal_name(report['reported_institution']))]
    if not matches:out['status']='no_matching_loaded_record';return out
    if len(matches)>1:out['status']='ambiguous';return out
    row=matches[0];conflicts=[]
    for field,fact in report['fields'].items():
        if fact.get('source')=='user_reported' and row.get(field) is not None and row[field]!=fact['value']:conflicts.append(field)
    out['status']='conflict' if conflicts else 'possible_match'
    # This is a candidate from authenticated data, never a new or resolved account ID.
    out['candidates']=[{id_key:row[id_key],'status':row.get('status'),
                       'catalog_ref':row.get('policy_ref' if domain=='policy' else 'product_ref')}]
    out['conflict_fields']=conflicts
    if read.get('baseline_ref') and not conflicts:out['baseline_ref']=read['baseline_ref']
    return out


def _read_status(work,path):
    for obs in reversed(work.get('observations') or []):
        if obs.get('name')=='profile_agent' and (obs.get('request') or {}).get('operation')=='inspect' and path in (obs.get('request') or {}).get('fields',[]):
            return obs.get('result') or {}
    return None


def _allowed(supervisor,work,min_seconds=4):
    budget=getattr(supervisor,'budget',None)
    return (work.get('tool_calls',0)<supervisor.max_tool_calls and budget is not None
            and budget.can_work(min_seconds=min_seconds,min_calls=1))


def _note(supervisor,code,**values):
    budget=getattr(supervisor,'budget',None)
    if budget is not None:budget.note(code,**values)


def prepare_contract_context(supervisor,work,*,inspect_fn=None,lookup_fn=None,latest_text_fn=None,contract_name=None):
    """A bounded preflight. At most one authenticated read and one public lookup.

    Never raises a service failure into the advice pipeline. No writes or
    approval proposal. Only the existing verified read observation can hydrate
    actual profile fields; the public result is a planning hint.
    ``contract_name`` is the user's answer to the server's own contract question;
    its terms are then already typed in the scoped registry, not in free text.
    """
    source=work['source'];ctx=source.get('consultation_context') or {}
    if latest_text_fn is None:
        from agent.supervisor.services.memory import latest_user_text
        latest_text_fn=latest_user_text
    text=latest_text_fn(source) or ''
    if text in SYNTHETIC:return None  # Never reuse stale reported terms on a correction/resume.
    if any(source.get(k) for k in ('basic_profile_changes','financial_profile_changes')):return None
    report=(extract_report(text,source.get('turn_id'),ctx.get('scoped_registry')) if contract_name is None
            else answered_report(contract_name,ctx.get('scoped_registry') or {},source.get('turn_id')))
    result={'schema_version':2,'source_digest':_digest(text),'source_turn_id':source.get('turn_id'),'records':[]}
    if not report:return result
    previous=ctx.get('reported_contracts_v2') or {}
    if previous.get('schema_version')==2 and previous.get('source_digest')==result['source_digest'] and previous.get('source_turn_id')==result['source_turn_id'] and previous.get('records'):
        return deepcopy(previous)
    collection,_,domain=COLLECTIONS[report['product_type']];path='financial_profile.'+collection
    read=_read_status(work,path)
    if read is None:
        if _allowed(supervisor,work) and getattr(supervisor.ports,'get_profile_fields',None) is not None:
            args={'operation':'inspect','instruction':'Read only the relevant existing contract collection','fields':[path],'is_temporary':True}
            work['tool_calls']=work.get('tool_calls',0)+1
            try:
                if inspect_fn is None:
                    from agent.supervisor.services.profile_inspection import inspect_fields
                    inspect_fn=inspect_fields
                read=inspect_fn(supervisor,work,[path])
            except Exception:read={'status':'failed','field_status':{path:'failed'},'profile':{}}
            work['observations'].append({'name':'profile_agent','request':args,'result':read})
        else:
            loaded=(source.get('financial_profile') or {})
            read={'field_status':{path:'available' if isinstance(loaded.get(collection),list) else 'not_loaded'},
                  'profile':{'financial_profile':{collection:loaded.get(collection)}}}
    report['profile_match']=profile_match(report,read)
    public={'status':'not_requested','source_kind':'public_catalog_only','entity_ref':None,'facts':[],'warnings':[]}
    if report.get('reported_name') and _allowed(supervisor,work,min_seconds=8):
        target={'kind':domain+'_name','name':report['reported_name']}
        if domain=='product' and report.get('reported_institution'):target['institution_name']=report['reported_institution']
        match=report['profile_match']
        candidates=match.get('candidates',[])
        public_id=candidates[0].get('catalog_ref') if match['status']=='possible_match' and len(candidates)==1 else None
        if isinstance(public_id,str) and 0<len(public_id)<=200 and not re.search(r'@|https?://|[\r\n]',public_id):
            target={'kind':domain+'_id','id':public_id}
        # A report may identify a catalogue product without identifying a private
        # account. Never send a private ID or an entire utterance to this service.
        work['tool_calls']=work.get('tool_calls',0)+1
        try:
            if lookup_fn is None:
                from agent.node_agents.search.retrieval import lookup_contract_reference
                lookup_fn=lookup_contract_reference
            public=lookup_fn(domain,target,FIELDS[domain])
            if target['kind'].endswith('_id') and public.get('status')=='matched':
                identities=[f for f in public.get('facts',[]) if f.get('field')==domain+'_name']
                if len(identities)!=1 or normal_name(identities[0].get('value'))!=normal_name(report['reported_name']) or (report.get('reported_institution') and normal_name(identities[0].get('institution_name'))!=normal_name(report['reported_institution'])):
                    public={'status':'unavailable','source_kind':'public_catalog_only','entity_ref':None,'facts':[],'warnings':['PROFILE_CATALOG_NAME_MISMATCH']}
        except Exception:public={**public,'status':'unavailable','warnings':['PUBLIC_CONTRACT_LOOKUP_FAILED']}
    elif report.get('reported_name'):public['status']='budget_skipped'
    report['public_reference']=public
    result['records']=[report]
    _note(supervisor,'CONTRACT_INTAKE',kind=report['product_type'],profile_status=report['profile_match']['status'],public_status=public['status'])
    return result
