"""Explicit public catalogue facts: no profile, policy eligibility or calculation.

The name is a search target, never a private holding/enrollment ID. Require a
quoted name or an explicitly labelled short name with a fixed lookup suffix.
"""
from dataclasses import dataclass
import re

@dataclass(frozen=True)
class Lookup:
    title: str
    agent: str
    example: str
    fields: dict

LOOKUPS={
 'product_facts_lookup':Lookup('특정 금융상품 공개 조건 조회','product','상품 "e-정기예금"의 금리와 가입조건 알려줘',{
     '금리':('rate_options','rate_type'),'가입조건':('eligible_member','join_method','special_condition','min_subscription_amount_krw'),
     '중도해지조건':('early_termination_terms','additional_note'),'중도상환조건':('early_repayment_terms','additional_note'),
     '상환방식':('repayment_method',),'판매조건':('eligible_member','join_method','additional_note')}),
 'policy_facts_lookup':Lookup('특정 정책 공개 내용 조회','policy','정책 "청년 지원사업"의 신청기간과 신청방법 알려줘',{
     '신청기간':('application_period','application_status','application_start_date','application_end_date'),
     '신청방법':('application_method','application_url'),'지원내용':('benefits','policy_description'),
     '자격조건':('eligibility_conditions','income_condition_note','min_age','max_age'),'중복수혜조건':('duplication_rules',)})
}

def split_lookups(question):
    """Split only a complete conjunction of explicit public targets and known fields."""
    if not isinstance(question,str) or len(question)>500:
        return []
    clauses = re.split(r'(?:와|과|그리고|및|,)\s*(?=(?:금융상품|상품|정책)\s*["“「])', question)
    if not 2 <= len(clauses) <= 4:
        return []
    clauses[-1] = re.sub(r'각각\s*(?=알려|조회|확인)', '', clauses[-1])
    parsed = []
    for index, clause in enumerate(clauses):
        scoped = clause.strip() + (' 알려줘' if index < len(clauses)-1 else '')
        match = parse_lookup(scoped)
        if not match:
            return []
        parsed.append((match[0],scoped,match[1]))
    return parsed


def parse_lookup(question, *, scoped=False):
    if not isinstance(question,str) or len(question)>500:return None
    # Branch selection is already locked by the caller. Preserve the entire
    # source scope, but parse the explicit named lookup clause at its literal suffix.
    original = question
    if scoped:
        markers = list(re.finditer(r'(?:금융상품|상품|정책)\s*["“「]', question))
        if len(markers) != 1:
            return None
        prefix = question[:markers[0].start()]
        if prefix.strip() and (not re.fullmatch(r'\s*[^.!?;\n]{1,100}(?:때(?:에는|는|에만|에|만)?|경우(?:에는|는|에만|에|만)?|하면|라면|한다면)\s*', prefix)
                               or re.search(r'제외|말고|아니라|하지\s*않|하지\s*말', prefix)):
            return None
        question = question[markers[0].start():]
    qualifier = re.match(r'^\s*([가-힣A-Za-z0-9· ]{2,40}?)\s+정책\s*["“「]',question)
    if qualifier:
        question = question[qualifier.end(1):]
    # Quotes preserve spaces inside names. Explicit public lookup only.
    pattern=r'\s*(?P<domain>금융상품|상품|정책)\s*["“「](?P<name>[가-힣A-Za-z0-9 .·()_\-]{2,80})["”」]\s*(?:의)?\s*(?P<fields>[가-힣\s,·/]{2,100}?)\s*(?:을|를)?\s*(?:알려\s*(?:줘|주세요|줄래)|조회\s*(?:해줘|해주세요|해)|확인\s*(?:해줘|해주세요|해))\s*[?!.。]*\s*'
    if scoped:
        pattern = pattern.replace(r'(?:을|를)?', r'(?:을|를|도)?')
    m=re.fullmatch(pattern,question)
    if not m:return None
    tid='policy_facts_lookup' if m['domain']=='정책' else 'product_facts_lookup';spec=LOOKUPS[tid]
    requested=re.sub(r'\s+','',m['fields']).strip();keys=re.split(r'와|과|그리고|,|·|/',requested)
    # Only accept complete known fields. "가입할 수 있어" must go to eligibility.
    if not keys or any(k not in spec.fields for k in keys):return None
    fields=list(dict.fromkeys(f for k in keys for f in spec.fields[k]))
    name=m['name'].strip()
    if len(name)<2:return None
    facts = {'lookup_name':{'value':name,'quote':m['name'],'source':'user_reported'},
             'lookup_fields':{'value':fields,'quote':m['fields'],'source':'user_reported'}}
    if tid=='policy_facts_lookup':
        from agent.consultation.policy_identity import public_matches
        ids=public_matches(name, qualifier[1].strip() if qualifier else '')
        if qualifier and not ids:
            return None
        if ids:
            facts['lookup_policy_ids']={'value':ids,'source':'catalog'}
    if scoped:
        facts['lookup_scope'] = {'value': original, 'source': 'user_reported'}
    return tid, facts
