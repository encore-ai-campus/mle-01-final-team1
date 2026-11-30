"""검색기의 반환을 명시 조건과 대조한다. LLM은 정형 조건을 뒤집을 수 없다."""
from __future__ import annotations
from copy import deepcopy
import re
from agent.search_spec import OPTION_FIELDS, NUMERIC, compare, number, benefit_type, RECORDS


def val(v):
    return v.get('value') if isinstance(v,dict) and 'value' in v else v


def _attribute(row, key):
    attrs=row['key_attributes']
    if key in {'application_status','disclosure_status'}:
        return attrs.get(key,row['availability'])
    if key=='semantic_score': return val(attrs.get(key))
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
    # v4 strict comparison must know rate basis. A missing basis is not equivalent.
    return expected is not None and basis==expected


def _sort_key(value,direction):
    return (1,0) if not number(value) else (0,-value if direction=='desc' else value)


def sort_for(spec,category):
    if spec.get('sort'): return spec['sort']
    if category=='loan': return [{'field':'min_rate','direction':'asc'},{'field':'max_rate','direction':'asc'}]
    if category in {'deposit','savings'}: return [{'field':'base_rate','direction':'desc'},{'field':'max_rate','direction':'desc'}]
    return [{'field':'semantic_score','direction':'desc'}]


def filter_and_order(hits,spec,domain):
    """같은 option이 모든 조건을 만족하도록 선택. 확인 불가능한 명시 필수값도 제외."""
    accepted=[]; unknown=0; excluded=0
    for hit in hits:
        h=deepcopy(hit)
        if domain=='product' and h['category'] not in spec.get('product_types',[]):
            excluded+=1; continue
        if h['eligibility']['status']=='ineligible': excluded+=1; continue
        filters=spec.get('filters',[])
        basic=[f for f in filters if domain!='product' or f['field'] not in OPTION_FIELDS]
        if any(_attribute(h,f['field']) is None or (f['field'] in {'application_status','disclosure_status'} and _attribute(h,f['field'])=='unknown' and not compare('unknown',f['op'],f['value'])) for f in basic): unknown+=1; continue
        if not all(_match_attribute(h,f) for f in basic): excluded+=1; continue
        if domain=='product':
            options=h['key_attributes'].get('rate_options',[])
            if not isinstance(options,list): raise ValueError('rate_options must be list')
            option_filters=[f for f in filters if f['field'] in OPTION_FIELDS]
            sorts=sort_for(spec,h['category']); matching=[]; indeterminate=False
            for o in options:
                if not isinstance(o,dict) or not isinstance(o.get('rate_option_id'),str) or not o['rate_option_id']: raise ValueError('missing rate option identity')
                values=[(_option_value(o,f['field']),_basis_compatible(h,o,f['field'])) for f in option_filters]
                if any(v is None or not b for v,b in values): indeterminate=True; continue
                if not all(compare(v,f['op'],f['value']) for (v,_),f in zip(values,option_filters)): continue
                def kval(s):
                    k=s['field']; return _option_value(o,k) if k in OPTION_FIELDS and _basis_compatible(h,o,k) else _attribute(h,k) if k not in OPTION_FIELDS else None
                key=tuple(_sort_key(kval(s),s['direction']) for s in sorts)
                # 명시 정렬의 첫 기준을 확인 못하면 순위를 확정하지 않는다.
                if (spec.get('sort') and any(kval(s) is None for s in sorts)) or (not spec.get('sort') and kval(sorts[0]) is None):
                    indeterminate=True; continue
                matching.append((key,o['rate_option_id'],o))
            if not matching:
                if indeterminate or not options: unknown+=1
                else: excluded+=1
                continue
            ids=[o[1] for o in matching]
            if len(ids)!=len(set(ids)): raise ValueError('duplicate rate option ID')
            matching.sort(key=lambda x:(x[0],x[1])); selected=matching[0][2]
            h['selected_rate_option_id']=selected['rate_option_id']
            if selected.get('disclosure_id'): h['disclosure_id']=selected['disclosure_id']
            # 다른 옵션을 계산용으로 오인하지 않도록 실제 선택 옵션만 전달한다.
            h['key_attributes']['rate_options']=[selected]
            h['_rank_key']=matching[0][0]
        else:
            h['_rank_key']=tuple(_sort_key(_attribute(h,s['field']),s['direction']) for s in sort_for(spec,h['category']))
            if spec.get('sort') and any(_attribute(h,s['field']) is None for s in spec['sort']): unknown+=1; continue
        accepted.append(h)
    # 대체 가능한 예/적금의 명시 비교 기준이 없으면 서로 다른 상품 유형을 단순 금리로 비교하지 않는다.
    if domain=='product' and len(spec.get('product_types',[]))>1 and not spec.get('sort'):
        accepted.sort(key=lambda h:(h['category'],h['_rank_key'],h['source_id']))
    else: accepted.sort(key=lambda h:(h['_rank_key'],h['source_id']))
    return accepted,unknown,excluded


def _money(text):
    m=re.fullmatch(r'\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(만\s*원|원)\s*',text)
    if not m: return None
    from decimal import Decimal
    v=Decimal(m[1].replace(',',''))*(10000 if '만' in m[2] else 1)
    return int(v) if v==int(v) else None


def enrich_policy_benefits(hit):
    """명확한 원문 매칭 문장만 수치로 구조화. 범위/구간/최대값/복합 문장은 추정하지 않는다."""
    for b in hit['key_attributes']['benefits']:
        if not isinstance(b,dict): raise ValueError('invalid benefit')
        if b.get('benefit_type'):
            b['benefit_type']=benefit_type(b['benefit_type'])
        text=b.get('description') or b.get('text')
        ref=b.get('evidence_ref')
        if not isinstance(text,str) or ref not in hit['evidence_refs']: continue
        # 원문이 한 가지 명확한 납입-정부 매칭 조건을 명시하는 좁은 형태만 처리.
        if any(x in text for x in ('최대','이내','이상','이하','최소','구간','차등','소득별','~','%', '또는','미지원','지원하지','지원 불가','지원불가','지원 제외','적립하지','미적립','지원 중단','지원중단')): continue
        pattern=r'(매월\s*)?(?:본인(?:이)?\s*)?([\d,]+(?:\.\d+)?\s*(?:만\s*원|원))\s*(?:을|를)?\s*(?:(?:납입|저축)(?:하면|\s*시|할\s*경우)|넣으면)[,\s]*(?:정부(?:가|에서)?\s*)([\d,]+(?:\.\d+)?\s*(?:만\s*원|원))\s*(?:을|를)?\s*(?:추가\s*|더\s*)?(?:지원|적립|매칭|넣(?:어|는다))'
        m=re.search(pattern,text)
        if not m: continue
        required,support=_money(m[2]),_money(m[3]); monthly=bool(m[1])
        if required is None or support is None: continue
        if b.get('benefit_type') not in (None,'matching_contribution'): continue
        b['benefit_type']='matching_contribution'
        b.setdefault('required_contribution_krw',{'value':required,'unit':'KRW/month' if monthly else 'KRW','evidence_ref':ref,'value_kind':'published_condition'})
        b.setdefault('support_amount_krw',{'value':support,'unit':'KRW/month' if monthly else 'KRW','evidence_ref':ref,'value_kind':'published_condition'})
        b.setdefault('contribution_frequency','monthly' if monthly else None); b.setdefault('support_accrual_frequency','monthly' if monthly else None)
        # 실제 지급 시점/지급 기간은 원문이 명확하지 않으면 null.
        b.setdefault('payment_timing',None); b.setdefault('duration_months',None)
        b.setdefault('source_quote',m[0]); b.setdefault('amount_kind','conditional')
    return hit


def validate_constraint_checks(hit,item,spec,domain):
    """정형 혜택 유형의 충돌은 Python에서 차단. 미정형 판단은 원문 인용을 강제한다."""
    constraints=spec.get('review_constraints',[])
    checks=item.get('constraint_checks',[])
    if not isinstance(checks,list) or len(checks)>len(constraints): raise ValueError('invalid constraint checks')
    idx={}
    for c in checks:
        if not isinstance(c,dict) or type(c.get('index')) is not int or not 0<=c['index']<len(constraints) or c['index'] in idx or c.get('status') not in {'matched','not_matched','unknown'}: raise ValueError('invalid constraint check')
        if c.get('status')=='matched' and (not isinstance(c.get('quote'),str) or not c['quote'] or not any(c.get('evidence_ref')==t.get('evidence_ref') and c['quote'] in t.get('text','') for t in hit.get('review_text',[]))): raise ValueError('constraint quote not grounded')
        idx[c['index']]=c
    benefits=hit['key_attributes'].get('benefits',[]) if domain=='policy' else []
    types={b.get('benefit_type') for b in benefits if isinstance(b,dict)}
    notes=[]
    for i,c in enumerate(constraints):
        k=c['kind']; v=c['value']; decision=idx.get(i,{}).get('status','unknown')
        if k=='require_benefit_type' and v in types: decision='matched'
        if k=='exclude_benefit_type' and v in types: decision='not_matched'
        # 원문 전체에 모든 혜택이 구조화됐는지 확인하지 않으면 부재를 확정하지 않는다.
        if k=='exclude_benefit_type' and v not in types and hit['key_attributes'].get('benefits_complete') is True: decision='matched'
        if c['required'] and decision!='matched': return False,notes
        if decision!='matched' or (i in idx and idx[i]['status']=='matched'):
            notes.append(f'텍스트 조건 검토: {k} / {v} ({decision})')
    return True,notes


def validate_facts(raw,spec,profile,domain):
    from agent.search_spec import FACT_FIELDS
    if not isinstance(raw,list) or len(raw)>30: raise ValueError('fact limit')
    ids=set(); targets=spec.get('targets',[]); result=[]
    for f in raw:
        if not isinstance(f,dict) or set(f)-{'fact_id','entity_ref','field','status','value','unit','as_of','evidence_ref','source_kind','baseline_ref','target_name','institution_name'}: raise ValueError('fact keys')
        if not isinstance(f.get('fact_id'),str) or not f['fact_id'] or f['fact_id'] in ids: raise ValueError('fact id')
        entity=f.get('entity_ref'); status=f.get('status'); source=f.get('source_kind')
        if not isinstance(entity,dict) or set(entity)!={'kind','id'} or not isinstance(entity['id'],str) or not entity['id'] or f.get('field') not in spec.get('fact_fields',[]) or f['field'] not in FACT_FIELDS[domain]: raise ValueError('fact entity or field')
        direct=any(t.get('kind')==entity['kind'] and t.get('id')==entity['id'] for t in targets)
        name_match=any(t['kind']==entity['kind'].replace('_id','_name') and t.get('name')==f.get('target_name') and (not t.get('institution_name') or t['institution_name']==f.get('institution_name')) for t in targets)
        if not (direct or name_match): raise ValueError('unrequested fact target')
        if status not in {'verified','user_reported','unknown','conflicting'} or source not in {'contract_snapshot','catalog','policy_record','user_report'} or 'value' not in f: raise ValueError('fact status')
        if status in {'unknown','conflicting'} and f['value'] is not None: raise ValueError('unknown fact has value')
        if status in {'verified','user_reported'} and f['value'] is None: raise ValueError('known fact lacks value')
        if status=='verified' and (not isinstance(f.get('evidence_ref'),str) or not f['evidence_ref']): raise ValueError('verified fact lacks evidence')
        if entity['kind'] in RECORDS:
            if source not in {'contract_snapshot','user_report'} or not any(r.get(entity['kind'])==entity['id'] for r in profile.get('financial_profile',{}).get(RECORDS[entity['kind']],[]) or []): raise ValueError('private fact source or identity')
            if source=='contract_snapshot' and (not f.get('baseline_ref') or f['baseline_ref']!=profile.get('baseline_ref')): raise ValueError('snapshot mismatch')
            if status=='verified' and source=='user_report': raise ValueError('user report not institution verified')
        elif source not in {'catalog','policy_record'}: raise ValueError('catalog fact source')
        elif f['field'] in {'annual_rate_pct','principal_krw','balance_krw','monthly_contribution_krw','monthly_payment_krw','original_principal_krw','contract_snapshot_ref'} and status in {'verified','user_reported'}: raise ValueError('public catalog cannot verify personal contract')
        if number(f['value']) and not f.get('unit'): raise ValueError('numeric fact unit missing')
        ids.add(f['fact_id']); result.append(deepcopy(f))
    if len({(f['entity_ref']['kind'],f['entity_ref']['id']) for f in result})>10: raise ValueError('too many fact entities')
    if len({(f['entity_ref']['kind'],f['entity_ref']['id'],f['field']) for f in result})!=len(result): raise ValueError('ambiguous fact values')
    return result
