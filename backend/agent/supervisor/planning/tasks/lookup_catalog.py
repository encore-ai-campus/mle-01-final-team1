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


# "언제 신청하고 어떻게 신청해?": the ending belongs to the question, not to a field.
_ASK = r'(?:은|을|를)?\s*(?:하(?:고|며|는지|나요|면\s*(?:돼|되나요|되는지))|해(?:야\s*(?:해|돼|하나요|하는지))?|할\s*수\s*있(?:어|나요|는지)|고|이고|이며)?'
# Everyday words for the same published fields.
_FIELD_WORDS = {
    'product_facts_lookup': {
        '금리': r'(?:기본|최고|우대)?\s*(?:금리|이율|이자율)', '가입조건': r'가입\s*(?:조건|대상|자격|방법)|우대\s*조건',
        '중도해지조건': r'중도\s*해지\s*(?:조건|이율|금리)?', '중도상환조건': r'중도\s*상환\s*(?:조건|수수료)?',
        '상환방식': r'상환\s*(?:방식|방법)', '판매조건': r'판매\s*조건'},
    'policy_facts_lookup': {
        '신청기간': r'(?:신청|접수|모집)\s*기간|언제(?:부터|까지)?\s*(?:신청|접수|모집)' + _ASK + r'|(?:신청|접수|모집)(?:은|을|를)?\s*언제(?:부터|까지)?' + _ASK, '신청방법': r'(?:신청|접수)\s*(?:방법|절차)|신청하는\s*법|(?:어떻게|어디서|어디에서)\s*(?:신청|접수)' + _ASK + r'|(?:신청|접수)(?:은|을|를)?\s*(?:어떻게|어디서|어디에서)' + _ASK,
        '지원내용': r'지원\s*(?:내용|금액|혜택)|혜택', '자격조건': r'(?:신청|지원)?\s*(?:자격|대상)(?:\s*조건)?|누가\s*(?:신청|받을)' + _ASK + r'(?:\s*수\s*있(?:어|나요|는지))?',
        '중복수혜조건': r'중복\s*(?:수혜|지원|신청)(?:\s*조건)?'},
}
_GENERIC_NAME = re.compile(r'(?:(?:요즘|최근|은행|청년|정기|자유|일반|금융)\s*)*(?:상품|적금|예금|대출|정책|지원금|지원\s*사업)?')
_LOOKUP_END = re.compile(r'(?:\s|을|를|이|가|은|는|도|좀|와|과|랑|이랑|하고|및|그리고|,|·|/)*(?:각각\s*)?'
                         r'(?:알려\s*(?:줘|주세요|줄래|줄래요|주라)|조회\s*(?:해줘|해주세요|해)|확인\s*(?:해줘|해주세요|해)|궁금해(?:요)?|'
                         r'뭐(?:야|예요|에요)|무엇(?:이야|인가요)?|어떻게\s*(?:돼|되나요|되어|해|하나요)(?:요)?|얼마(?:야|예요|인가요)?|언제(?:야|까지야|예요|인가요)?|어때(?:요)?)?\s*[?!.。]*\s*')


_MORE_THAN_LOOKUP = re.compile(r'추천|비교|계산|말고|아니라|제외|빼고|유리|보다|제일|가장|맞아|맞나|더\s*(?:좋|나)|다른|내가|제가|나도|저도|나는|저는|우리|않|없|\d')


def stated_fields(question, tid, names=()):
    """Published fields the question itself asks for, in everyday words.

    Names are removed first, so a word inside a policy title is not a request.
    """
    for name in names:
        question = question.replace(name, ' ')
    return [key for key, pattern in _FIELD_WORDS[tid].items() if re.search(pattern, question)]


def _harmless(words):
    """Wording around known fields ("는 얼마고", "는 누구야?") that asks nothing else.

    A second sentence, a number, a condition or a personal question is not
    harmless: this lookup would silently leave it unanswered.
    """
    return (len(words) <= 20 and not _MORE_THAN_LOOKUP.search(words)
            and re.fullmatch(r'[가-힣\s,·/]*[?!.。]*\s*', words) is not None)


# "다른 질문인데, …": words that only open a new question, never part of a name.
_LEAD_IN = re.compile(r'^\s*(?:(?:다른\s*(?:질문|얘기|이야기)(?:인데(?:요)?|이야|이에요)?|그건\s*그렇고|이번(?:에는|엔)|하나\s*더(?:\s*(?:물어볼게|궁금한데))?|그리고|추가로)(?:\s*[,.]\s*|\s+))+')


def _parse_plain(question, tid):
    """One named record followed only by known fields: `카카오뱅크 자유적금 금리랑 가입조건 알려줘`.

    The router already chose this lookup. The name is whatever precedes the first
    field word, exactly as written; the search then matches it or finds nothing.
    """
    words = _FIELD_WORDS[tid]
    found = sorted((m.start(), -m.end(), key) for key, pattern in words.items() for m in re.finditer(pattern, question))
    if not found:
        return None
    name = question[:found[0][0]]
    name = _LEAD_IN.sub('', name)
    name = re.sub(r'^\s*(?:(?:혹시|그럼|그러면|저기)\s+)?(?:(?:금융상품|상품|정책)\s+)?', '', name)
    name = re.sub(r'(?:의|은|는|이|가)?\s*$', '', name.strip(' ,"\'“”‘’「」'))
    if (not re.fullmatch(r'[가-힣A-Za-z0-9 .·()_\-]{2,80}', name) or _GENERIC_NAME.fullmatch(name)
            or re.search(r'추천|비교|계산|말고|아니라|제외|매달|매월|(?:그|이|저)\s*(?:상품|적금|예금|정책)|(?:첫|두|세)\s*번째|\d\s*(?:원|만원|개월)', name)):
        return None
    keys, position = [], found[0][0]
    for start, end, key in found:
        end = -end
        if start < position:
            continue
        if keys and not _harmless(question[position:start]):
            return None
        keys.append(key); position = end
    if not _LOOKUP_END.fullmatch(question[position:]) and not _harmless(question[position:]):
        return None
    return name, list(dict.fromkeys(keys)), question[found[0][0]:position]


def parse_lookup(question, *, scoped=False, template_id=None):
    """`template_id` is the already locked lookup; only it admits a plain name."""
    parsed = _parse_labelled(question, scoped=scoped)
    if parsed is not None or template_id not in LOOKUPS or not isinstance(question,str) or len(question)>500:
        return parsed
    plain = _parse_plain(question, template_id)
    if plain is None:
        return None
    name, keys, quote = plain
    spec = LOOKUPS[template_id]
    return template_id, _lookup_facts(template_id, name, list(dict.fromkeys(f for k in keys for f in spec.fields[k])), quote)


def _lookup_facts(tid, name, fields, quote, qualifier=''):
    facts = {'lookup_name':{'value':name,'quote':name,'source':'user_reported'},
             'lookup_fields':{'value':fields,'quote':quote,'source':'user_reported'}}
    if tid=='policy_facts_lookup':
        from agent.consultation.policy_identity import public_matches
        ids=public_matches(name, qualifier)
        if qualifier and not ids:
            return None
        if ids:
            facts['lookup_policy_ids']={'value':ids,'source':'catalog'}
    return facts


def _parse_labelled(question, *, scoped=False):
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
    requested=re.sub(r'\s+','',m['fields']).strip();keys=re.split(r'와|과|그리고|이랑|랑|하고|및|,|·|/',requested)
    # Only accept complete known fields. "가입할 수 있어" must go to eligibility.
    if not keys or any(k not in spec.fields for k in keys):return None
    fields=list(dict.fromkeys(f for k in keys for f in spec.fields[k]))
    name=m['name'].strip()
    if len(name)<2:return None
    facts = _lookup_facts(tid, name, fields, m['fields'], qualifier[1].strip() if qualifier else '')
    if facts is None:
        return None
    if scoped:
        facts['lookup_scope'] = {'value': original, 'source': 'user_reported'}
    return tid, facts
