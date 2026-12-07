"""Approved candidate fields -> source-scoped text references, without inferring new facts."""
from __future__ import annotations
import re
from copy import deepcopy
from urllib.parse import quote, urlsplit

RAW_LINK = re.compile(r'(?i)(?:https?://|www\.|javascript:|data:|mailto:)')
LABELS = {
    'application_start_date': '자료상 신청 시작일',
    'application_end_date': '자료상 신청 종료일',
    'application_period': '자료상 신청 기간',
    'application_method': '자료상 신청 방법',
    'income_condition_note': '자료상 소득 요건',
    'min_age': '자료상 최소 연령',
    'max_age': '자료상 최대 연령',
    'benefit_description': '자료상 지원 내용 및 조건',
    'policy_description': '정책 공시 설명',
    'eligible_member': '공시상 가입 대상',
    'special_condition': '공시상 우대 및 특별 조건',
    'additional_note': '공시상 추가 유의사항',
    'join_method': '공시상 가입 방법',
    'disclosure_start_date': '자료상 공시 시작일',
    'disclosure_end_date': '자료상 공시 종료일',
}


def safe_source_text(value):
    """Complete original scalar only. Links remain in cards, not free text."""
    return (isinstance(value,str) and 0 < len(value.strip()) <= 2400
            and not RAW_LINK.search(value) and not any(s in value for s in ('[[', ']]', '<', '>'))
            and all(ord(c)>=32 or c in '\n\r\t' for c in value))


def safe_public_url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c) < 32 for c in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ('http', 'https') and parsed.hostname and parsed.username is None and parsed.password is None:
            return value
    except ValueError:
        pass
    return None


def policy_field_evidence(candidate, field, refs):
    """Match exact source entity/field, never a generic candidate reference or substring."""
    pid=candidate.get('policy_id')
    if not isinstance(pid,str) or not pid: return None
    # processed references and direct property references are current search adapters' contracts.
    for ref in (f'youth_policy|{pid}|{field}|processed', f'neo4j:YouthPolicy:{quote(pid,safe="")}#{field}'):
        if ref in refs: return ref
    return None


def add_source_texts(resolved, out, candidate, candidate_key):
    """Only fields from an accepted current candidate. No LLM summary or inferred age bounds."""
    item=resolved.items[candidate_key]; c=item['context']
    if c['agent'] not in ('policy','product'): return
    attrs=candidate.get('key_attributes') or {}
    if not isinstance(attrs,dict): return
    refs=set(candidate['evidence_refs']) & set(out['evidence_refs'])
    common={**item['internal']['source'],'candidate_ref':deepcopy(item['payload'])}

    def add(field,value,path,ref):
        if not isinstance(ref,str) or ref not in refs or not safe_source_text(value): return
        # No clipped source string: context and server substitution are the exact same value.
        p={**common,'field':field,'label':LABELS[field],'source_path':path,
           'value':value,'evidence_ref':ref,'candidate_name':c['name'],'availability':c['availability'],
           'eligibility_status':c['eligibility']['status']}
        if len(value)==2400: p['may_be_truncated']=True
        resolved.add('T',p,context={'candidate_key':candidate_key,'field':field,'label':LABELS[field],
                    'value':value,'availability':c['availability'],'eligibility_status':c['eligibility']['status'],
                    **({'may_be_truncated':True} if p.get('may_be_truncated') else {})},
                    internal={'candidate_key':candidate_key})

    if c['agent']=='product':
        # The current search adapter provides direct property refs for catalog/disclosure fields.
        # If an opaque evidence ID cannot be bound to its field, do not guess the association.
        pid=candidate.get('product_id'); did=candidate.get('disclosure_id')
        for field in ('eligible_member','special_condition','additional_note','join_method','disclosure_start_date','disclosure_end_date'):
            is_date=field.startswith('disclosure_'); identifier=did if is_date else pid
            if isinstance(identifier,str) and identifier:
                label='ProductDisclosure' if is_date else 'FinancialProduct'
                ref=f'neo4j:{label}:{quote(identifier,safe="")}#{field}'
                add(field,attrs.get(field),f'key_attributes.{field}',ref)
        return

    # The benefit's explicit reference is attached by the search adapter to the original description.
    # Keep all qualifiers (max, period, eligibility) together; never extract a bare amount as a benefit.
    for i,b in enumerate(attrs['benefits'] if isinstance(attrs.get('benefits'),list) else []):
        if i>=30: break
        if isinstance(b,dict):
            add('benefit_description',b.get('description'),f'key_attributes.benefits.{i}.description',b.get('evidence_ref'))
    for field in ('policy_description', 'application_start_date', 'application_end_date',
                  'application_period', 'application_method', 'income_condition_note'):
        # If both exact dates are available, avoid a duplicate unformatted period string.
        if field=='application_period' and all(safe_source_text(attrs.get(f)) and policy_field_evidence(candidate,f,refs)
                                               for f in ('application_start_date','application_end_date')):
            continue
        add(field,attrs.get(field),f'key_attributes.{field}',policy_field_evidence(candidate,field,refs))
    # The catalog may contain numeric age defaults with age_limit_flag=N. Never infer those as eligibility.
    if attrs.get('age_limit_flag')=='Y':
        for field in ('min_age','max_age'):
            value=attrs.get(field)
            if type(value) is int and 0 < value <= 120:
                add(field,str(value)+'세',f'key_attributes.{field}',policy_field_evidence(candidate,field,refs))
