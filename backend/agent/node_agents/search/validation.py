"""Validate retrieved results; a model cannot override mandatory structured conditions."""
from __future__ import annotations
from copy import deepcopy
import re
from agent.contracts.search_spec import OPTION_FIELDS, NUMERIC, compare, number, benefit_type, RECORDS
from agent.contracts.retrieval import discovery_requested, fact_matches_target
from .retrieval_stability import balanced_pool, known_benefit_conflict, order_policy_hits, parse_krw


def val(v):
    return v.get('value') if isinstance(v,dict) and 'value' in v else v


def _attribute(row, key):
    attrs=row['key_attributes']
    if key in {'application_status','disclosure_status'}:
        return attrs.get(key,row['availability'])
    return val(attrs.get(key))


def _match_attribute(hit, condition):
    actual=_attribute(hit,condition['field'])
    if condition['field']=='join_method' and isinstance(actual,list):
        return any(compare(v,condition['op'],condition['value']) for v in actual)
    return compare(actual,condition['op'],condition['value'])


def _option_value(option,key):
    v=val(option.get(key))
    if key in NUMERIC and not number(v): return None
    if key in {'base_rate','max_rate','min_rate','average_rate'}:
        metric=option.get(key)
        if not isinstance(metric,dict) or metric.get('unit')!='%/year': return None
    if key=='term_months' and isinstance(option.get(key),dict) and option[key].get('unit')!='month': return None
    return v


def _basis_compatible(hit,option,field):
    if field not in {'base_rate','max_rate','min_rate','average_rate'}: return True
    basis=val(option.get(field+'_basis'))
    expected=({'base_rate':'advertised_base_rate','max_rate':'advertised_max_rate'} if hit['category']!='loan' else {'max_rate':'advertised_range','min_rate':'advertised_range','average_rate':'average_new_loans'}).get(field)
    return expected is not None and basis==expected


def _sort_key(value,direction):
    return (1,0) if not number(value) else (0,-value if direction=='desc' else value)


# 예금·적금의 최고금리 순은 우대조건을 모두 채웠을 때의 순서다. 최고금리가 같으면
# 조건 없이 받는 기본금리가 높은 상품을 앞에 둔다(상품 ID 순으로 정하지 않는다).
# 순위만 정하는 보조 기준이라, 기본금리가 없는 상품을 제외하는 근거로 쓰지 않는다.
_MAX_RATE_TIEBREAK={'field':'base_rate','direction':'desc'}


def sort_for(spec,category):
    if spec.get('sort'):
        sort=spec['sort']
        if (category in {'deposit','savings'} and sort[-1]=={'field':'max_rate','direction':'desc'}
                and all(s['field']!='base_rate' for s in sort)):
            return [*sort,_MAX_RATE_TIEBREAK]
        return sort
    if category=='loan': return [{'field':'min_rate','direction':'asc'},{'field':'max_rate','direction':'asc'}]
    if category in {'deposit','savings'}: return [{'field':'base_rate','direction':'desc'},{'field':'max_rate','direction':'desc'}]
    return [{'field':'semantic_score','direction':'desc'}]


# A requested amount checked against a disclosed limit (`limit gte amount`): only a
# known, smaller limit excludes. An unlisted limit is a condition for the user to
# confirm (the same rule as monthly_contribution below), not an unverifiable match.
AMOUNT_LIMIT_FIELDS=frozenset({'monthly_limit_krw','principal_limit_krw'})
# 최소 가입금액은 반대 방향(`minimum lte amount`)의 같은 조건이다. 공시 상품의 대부분
# (예금 434개 중 408개)이 값을 싣지 않아, 미공시를 제외하면 후보가 공시된 일부로 줄어든다.
AMOUNT_MINIMUM_FIELDS=frozenset({'min_subscription_amount_krw'})
_OPEN_AMOUNT_OPS={**dict.fromkeys(AMOUNT_LIMIT_FIELDS,('gte','gt')),
                  **dict.fromkeys(AMOUNT_MINIMUM_FIELDS,('lte','lt'))}


def _open_limit(hit,condition):
    return (condition['op'] in _OPEN_AMOUNT_OPS.get(condition['field'],())
            and _attribute(hit,condition['field']) is None)


def candidate_order(candidate, sort):
    """Re-use the validated option and units when merging independently ranked lists."""
    options = candidate['key_attributes'].get('rate_options') or []
    sort = sort_for({'sort': sort}, candidate.get('product_type'))
    def value(field):
        if options and field in OPTION_FIELDS:
            return _option_value(options[0], field)
        return _attribute(candidate, field)
    return tuple(_sort_key(value(rule['field']), rule['direction']) for rule in sort)


def filter_and_order(hits,spec,domain,*,monthly_contribution=None,diagnostics=None):
    """One actual option must satisfy every condition. Unknown mandatory values fail closed."""
    accepted=[]; unknown=0; excluded=0
    def count(code):
        if diagnostics is not None:
            diagnostics[code] = diagnostics.get(code, 0) + 1
    for hit in hits:
        h=deepcopy(hit)
        if domain=='product' and h['category'] not in spec.get('product_types',[]):
            count('type_mismatch'); excluded+=1; continue
        if (domain == 'policy' and not discovery_requested(domain, spec)
                and not (spec.get('retrieval') or {}).get('target_regions')
                and ((h.get('key_attributes') or {}).get('region_match') or {}).get('status') == 'different_area'):
            excluded += 1
            continue
        if domain=='policy' and discovery_requested(domain,spec):
            if (spec.get('retrieval') or {}).get('temporal_scope','include_expired')=='current' and h['availability'] in {'expired','upcoming'}: excluded+=1; continue
        elif h['eligibility']['status']=='ineligible':
            availability = h.get('availability')
            count('expired' if availability == 'expired' else 'upcoming' if availability == 'upcoming' else 'ineligible')
            excluded+=1; continue
        if h['category'] == 'savings' and number(monthly_contribution):
            limit = _attribute(h, 'monthly_limit_krw')
            if number(limit) and limit < monthly_contribution:
                count('monthly_limit'); excluded += 1
                continue
        filters=spec.get('filters',[])
        basic=[f for f in filters if domain!='product' or f['field'] not in OPTION_FIELDS]
        open_limits=[f['field'] for f in basic if _open_limit(h,f)]
        if open_limits:
            h['_unverified_limits']=open_limits
            basic=[f for f in basic if not _open_limit(h,f)]
        if any(_attribute(h,f['field']) is None or (f['field'] in {'application_status','disclosure_status'} and _attribute(h,f['field'])=='unknown' and not compare('unknown',f['op'],f['value'])) for f in basic):
            count('attribute_unknown'); unknown+=1; continue
        if not all(_match_attribute(h,f) for f in basic):
            count('attribute_mismatch'); excluded+=1; continue
        if domain=='product':
            options=h['key_attributes'].get('rate_options',[])
            if not isinstance(options,list):
                count('rate_options_invalid'); unknown+=1; continue
            option_filters=[f for f in filters if f['field'] in OPTION_FIELDS]
            sorts=sort_for(spec,h['category']); matching=[]; indeterminate=False
            for o in options:
                # An option without identity cannot be cited; it only makes the hit indeterminate.
                if not isinstance(o,dict) or not isinstance(o.get('rate_option_id'),str) or not o['rate_option_id']: indeterminate=True; continue
                values=[(_option_value(o,f['field']),_basis_compatible(h,o,f['field'])) for f in option_filters]
                if any(v is None or not b for v,b in values): indeterminate=True; continue
                if not all(compare(v,f['op'],f['value']) for (v,_),f in zip(values,option_filters)): continue
                def kval(s):
                    k=s['field']; return _option_value(o,k) if k in OPTION_FIELDS and _basis_compatible(h,o,k) else _attribute(h,k) if k not in OPTION_FIELDS else None
                key=tuple(_sort_key(kval(s),s['direction']) for s in sorts)
                if (spec.get('sort') and any(kval(s) is None for s in spec['sort'])) or (not spec.get('sort') and kval(sorts[0]) is None):
                    indeterminate=True; continue
                matching.append((key,o['rate_option_id'],o))
            if not matching:
                if indeterminate or not options:
                    count('rate_options_missing' if not options else 'option_or_sort_unknown'); unknown+=1
                else:
                    count('option_mismatch'); excluded+=1
                continue
            ids=[o[1] for o in matching]
            if len(ids)!=len(set(ids)):
                count('option_identity_conflict'); unknown+=1; continue  # ambiguous option identity
            matching.sort(key=lambda x:(x[0],x[1])); selected=matching[0][2]
            h['selected_rate_option_id']=selected['rate_option_id']
            if selected.get('disclosure_id'): h['disclosure_id']=selected['disclosure_id']
            h['key_attributes']['rate_options']=[selected]
            h['_rank_key']=matching[0][0]
        else:
            if known_benefit_conflict(h,spec): excluded+=1; continue
            h['_rank_key']=tuple(_sort_key(_attribute(h,s['field']),s['direction']) for s in sort_for(spec,h['category']))
            if spec.get('sort') and any(_attribute(h,s['field']) is None for s in spec['sort']): unknown+=1; continue
        count('accepted'); accepted.append(h)
    if domain=='product' and len(spec.get('product_types',[]))>1 and not spec.get('sort'):
        accepted.sort(key=lambda h:(h['category'],h['_rank_key'],h['source_id']))
        accepted=balanced_pool(accepted,spec,domain)
    elif domain=='policy' and not spec.get('sort'):
        accepted = order_policy_hits(accepted, spec)
    else: accepted.sort(key=lambda h:(h['_rank_key'],h['source_id']))
    return accepted,unknown,excluded


def enrich_policy_benefits(hit):
    """Only extract unambiguous, source-backed amounts. No inferred tiers/caps or payment dates."""
    # A malformed benefit entry carries no usable fact; drop it, keep the policy.
    hit['key_attributes']['benefits']=[b for b in hit['key_attributes']['benefits'] if isinstance(b,dict)]
    for b in hit['key_attributes']['benefits']:
        if b.get('benefit_type'):
            b['benefit_type']=benefit_type(b['benefit_type'])
        text=b.get('description') or b.get('text')
        ref=b.get('evidence_ref')
        if not isinstance(text,str) or ref not in hit['evidence_refs']: continue
        if any(x in text for x in ('최대','이내','이상','이하','최소','구간','차등','소득별','~','%', '또는','미지원','지원하지','지원 불가','지원불가','지원 제외','적립하지','미적립','지원 중단','지원중단')): continue
        # Do not extract a match from an ambiguous multi-match or clipped text.
        pattern=r'(매월\s*)?(?:본인(?:이)?\s*)?([\d,]+(?:\.\d+)?\s*(?:만\s*원|원))\s*(?:을|를)?\s*(?:(?:납입|저축)(?:하면|\s*시|할\s*경우)|넣으면)[,\s]*(?:정부(?:가|에서)?\s*)([\d,]+(?:\.\d+)?\s*(?:만\s*원|원))\s*(?:을|를)?\s*(?:추가\s*|더\s*)?(?:지원|적립|매칭|넣(?:어|는다))'
        matches=list(re.finditer(pattern,text))
        if len(matches)!=1 or len(text)>=2400: continue
        m=matches[0]
        required,support=parse_krw(m[2]),parse_krw(m[3]); monthly=bool(m[1])
        if required is None or support is None: continue
        if b.get('benefit_type') not in (None,'matching_contribution'): continue
        b['benefit_type']='matching_contribution'
        b.setdefault('required_contribution_krw',{'value':required,'unit':'KRW/month' if monthly else 'KRW','evidence_ref':ref,'value_kind':'published_condition'})
        b.setdefault('support_amount_krw',{'value':support,'unit':'KRW/month' if monthly else 'KRW','evidence_ref':ref,'value_kind':'published_condition'})
        b.setdefault('contribution_frequency','monthly' if monthly else None); b.setdefault('support_accrual_frequency','monthly' if monthly else None)
        b.setdefault('payment_timing',None); b.setdefault('duration_months',None)
        b.setdefault('source_quote',m[0]); b.setdefault('amount_kind','conditional')
    return hit


def _norm_text(value):
    return ' '.join(value.split()) if isinstance(value,str) else ''


def _grounded_quote(hit,check):
    quote=_norm_text(check.get('quote'))
    return bool(quote) and any(check.get('evidence_ref')==t.get('evidence_ref') and quote in _norm_text(t.get('text'))
                               for t in hit.get('review_text',[]) if isinstance(t,dict))


def organization_applicant(hit,item):
    """선택기가 신청 주체를 기업·기관으로 판단하고 그 근거 인용이 실제 원문(또는 정책명)에 있으면 True.

    인용이 원문에 없거나 형식이 틀리면 판단을 쓰지 않는다(후보를 유지한다).
    """
    a=item.get('applicant')
    if not isinstance(a,dict) or a.get('type')!='organization': return False
    quote=_norm_text(a.get('quote'))
    return bool(quote) and (_grounded_quote(hit,a) or quote in _norm_text(hit.get('name')))


def validate_constraint_checks(hit,item,spec,domain):
    """Structured conflicts take precedence; a text match needs a grounded quote.

    A malformed, duplicate or ungrounded model check is ignored (the constraint stays
    'unknown'); it never invalidates the whole selection. A required constraint with
    contrary evidence (not_matched) excludes the candidate. One the catalog cannot
    confirm (unknown, e.g. a loan limit the disclosure does not publish) keeps the
    candidate as conditional: the returned note makes the caller mark it needs_check.
    """
    constraints=spec.get('review_constraints',[])
    checks=item.get('constraint_checks',[])
    idx={}
    for c in checks if isinstance(checks,list) else []:
        if (not isinstance(c,dict) or type(c.get('index')) is not int or not 0<=c['index']<len(constraints)
                or c['index'] in idx or c.get('status') not in {'matched','not_matched','unknown'}):
            continue
        if c['status']=='matched' and not _grounded_quote(hit,c):
            continue
        idx[c['index']]=c
    benefits=hit['key_attributes'].get('benefits',[]) if domain=='policy' else []
    types={b.get('benefit_type') for b in benefits if isinstance(b,dict)}
    notes=[]
    for i,c in enumerate(constraints):
        k=c['kind']; v=c['value']; decision=idx.get(i,{}).get('status','unknown')
        if k=='require_benefit_type' and v in types: decision='matched'
        if k=='require_benefit_type' and v not in types and hit['key_attributes'].get('benefits_complete') is True: decision='not_matched'
        if k=='exclude_benefit_type' and v in types: decision='not_matched'
        if k=='exclude_benefit_type' and v not in types and hit['key_attributes'].get('benefits_complete') is True: decision='matched'
        if c['required'] and decision=='not_matched': return False,notes
        if decision!='matched':
            notes.append(f'필수 조건 확인 필요: {v}' if c['required'] else f'텍스트 조건 검토: {k} / {v} ({decision})')
    return True,notes


FACT_KEYS=frozenset({'fact_id','entity_ref','field','status','value','unit','as_of','evidence_ref','source_kind','baseline_ref','target_name','institution_name'})
PERSONAL_CONTRACT_FIELDS=frozenset({'annual_rate_pct','principal_krw','balance_krw','monthly_contribution_krw','monthly_payment_krw','original_principal_krw','contract_snapshot_ref','amount_krw','opened_at','maturity_date','early_termination_terms','early_repayment_terms'})


def _fact_error(f,spec,profile,domain,discovery):
    """Reason one fact is unusable, or None. Never repairs a value."""
    from agent.contracts.search_spec import FACT_FIELDS
    if not isinstance(f,dict) or set(f)-FACT_KEYS: return 'fact keys'
    if not isinstance(f.get('fact_id'),str) or not f['fact_id']: return 'fact id'
    entity=f.get('entity_ref'); status=f.get('status'); source=f.get('source_kind')
    if not isinstance(entity,dict) or set(entity)!={'kind','id'} or not isinstance(entity['id'],str) or not entity['id'] or f.get('field') not in spec.get('fact_fields',[]) or f['field'] not in FACT_FIELDS[domain]: return 'fact entity or field'
    matched=any(fact_matches_target(t,f) for t in spec.get('targets',[]))
    if not (matched or (discovery and entity['kind']==domain+'_id' and source==('policy_record' if domain=='policy' else 'catalog') and status=='verified' and isinstance(f.get('target_name'),str) and f['target_name'].strip())): return 'unrequested fact target'
    if status not in {'verified','user_reported','unknown','conflicting'} or source not in {'contract_snapshot','catalog','policy_record','user_report'} or 'value' not in f: return 'fact status'
    if status in {'unknown','conflicting'} and f['value'] is not None: return 'unknown fact has value'
    if status in {'verified','user_reported'} and f['value'] is None: return 'known fact lacks value'
    if status=='verified' and (not isinstance(f.get('evidence_ref'),str) or not f['evidence_ref']): return 'verified fact lacks evidence'
    if entity['kind'] in RECORDS:
        if source not in {'contract_snapshot','user_report'} or not any(r.get(entity['kind'])==entity['id'] for r in profile.get('financial_profile',{}).get(RECORDS[entity['kind']],[]) or []): return 'private fact source or identity'
        if source=='contract_snapshot' and (not f.get('baseline_ref') or f['baseline_ref']!=profile.get('baseline_ref')): return 'snapshot mismatch'
        if status=='verified' and source=='user_report': return 'user report not institution verified'
    elif entity['kind']!=domain+'_id' or source!=('catalog' if domain=='product' else 'policy_record'): return 'catalog fact source'
    elif f['field'] in PERSONAL_CONTRACT_FIELDS and status in {'verified','user_reported'}: return 'public catalog cannot verify personal contract'
    if number(f['value']) and not f.get('unit'): return 'numeric fact unit missing'
    return None


def validate_facts(raw,spec,profile,domain):
    """Strict list contract, per-fact isolation.

    A malformed or unauthorised fact is dropped (its target then counts as missing,
    so the search is `partial`); it never fails the whole search and is never
    repaired into a value. Two different values for one entity/field become a
    single `conflicting` fact. Only a broken list or too many entities raise.
    """
    if not isinstance(raw,list) or len(raw)>30: raise ValueError('fact limit')
    discovery=discovery_requested(domain,spec)
    ids=set(); by_key={}
    for f in raw:
        if _fact_error(f,spec,profile,domain,discovery) or f['fact_id'] in ids: continue
        ids.add(f['fact_id'])
        key=(f['entity_ref']['kind'],f['entity_ref']['id'],f['field'])
        old=by_key.get(key)
        if old is None: by_key[key]=deepcopy(f)
        elif old['value']!=f['value'] or old['status']!=f['status']:
            by_key[key]={**old,'status':'conflicting','value':None}
    result=list(by_key.values())
    if len({(f['entity_ref']['kind'],f['entity_ref']['id']) for f in result})>(3 if discovery else 10): raise ValueError('too many fact entities')
    return result
