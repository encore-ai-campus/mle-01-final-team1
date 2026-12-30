"""Server-owned, per-consultation inputs. Values are user reports, not DB records.
Only unambiguous explicit expressions are parsed here. No financial recommendation,
no guessed age/income, and no implicit write. Unknown fields go through an explicit
clarification response rather than a repeat Profile/Memory lookup.
"""
from __future__ import annotations
from copy import deepcopy
from decimal import Decimal
import re
from datetime import date
from agent.consultation.amounts import OTHER_OWNER, literal_clauses, personal_funding_text, unsafe_statement, DEPOSIT_TOTAL, OWN_FUNDS, SAVING_TERM, DURATION, MONEY, MONEY_MAX, parse_money, parse_monthly_savings_shorthand
from agent.consultation.amounts import MONTHLY, parse_months as parse_duration
from .field_labels import CHOICES, choice_code, label_for
from .savings_terms import initial_bound, minimum_requested
from agent.consultation.clarification import plain_money, extend_inputs, derive_deposit, resolve_intake, actual_text

_REGION = (
    r'서울(?:특별시)?|세종(?:특별자치시)?|제주(?:특별자치도)?|'
    r'(?:부산|대구|인천|광주|대전|울산)(?:광역시)?|경기(?:도)?|'
    r'강원(?:특별자치도|도)?|전북(?:특별자치도)?|전라[남북]도|'
    r'충청[남북]도|경상[남북]도|충북|충남|전남|경북|경남'
)
_RESIDENCE = re.compile(
    rf'(?:^|[.!?\n])\s*(?:(?:저는|제가|저희는|저희가)\s*)?(?:현재\s*)?'
    rf'(?P<sido>{_REGION})(?:\s+(?P<sigungu>[가-힣]{{1,12}}[시군구]))?\s*'
    r'(?:에\s*(?:사는|살고|살아요|거주)|거주)'
)
# District-only self statement ("27살이고 영암군에 살아요"). The province is never
# guessed; a bare sido name with 시 ("부산시에 살아요") is not a district.
_DISTRICT_ONLY = re.compile(
    r'(?:^|[.!?\n])\s*(?:(?:저는|제가|저희는|저희가)\s*)?(?:현재\s*)?'
    r'(?:(?!(?:친구|부모|자녀|형제|동생|배우자|가족|회사|직장|학교))[^.!?\n]){0,30}?'
    rf'(?<![가-힣])(?!(?:{_REGION})시?\s*에)(?P<sigungu>[가-힣]{{1,10}}[시군구])\s*'
    r'(?:에\s*(?:사는|살고|살아요|살아|삽니다|거주)|거주)'
)
_HOUSEHOLD = re.compile(
    r'(?:^|[.!?\n])\s*(?:(?:저는|제가|저희는|저희가)\s*[^.!?\n]{0,45}?|'
    r'(?:\d{1,3}\s*(?:세|살)\s*)?)(?<!\d)(?P<v>[1-9]\d?)\s*인\s*가구'
    r'\s*(?:입니다|이에요|예요|이고|이며|에 해당)'
)
_SELF_AGE = re.compile(
    r'(?:^|[.!?\n])\s*(?:(?:저는|제가|제\s*나이는)\s*'
    r'(?:(?!(?:친구|부모|자녀|형제|동생|배우자|가족))[^.!?\n]){0,45}?)?'
    r'(?<!\d)(?:만\s*)?(?P<v>\d{1,3})\s*(?:세|살)\s*'
    r'(?=입니다|이에요|예요|이고|이며|[1-9]\d?\s*인\s*가구)'
)


FIELDS = {
 'monthly_contribution_krw': ('월 저축 가능액', 'money'),
 'term_months': ('희망 저축 또는 예치 기간', 'months'),
 'initial_savings_krw': ('현재 모아둔 저축액', 'money'),
 'deposit_total_krw': ('운용할 전체 보유자금', 'money'),
 'emergency_reserve_krw': ('별도로 보관할 비상금', 'money'),
 'deposit_principal_krw': ('예치 예정 금액', 'money'),
 'jeonse_deposit_krw': ('전세보증금', 'money'),
 'own_funds_krw': ('전세에 사용할 자기자금', 'money'),
 'tenure_months': ('근속기간', 'months'),
 'monthly_average_remuneration_krw': ('월 평균 보수액', 'money'),
 'age': ('나이', 'age'),
 'exam_type': ('시험 종류', 'text'), 'exam_date': ('시험 응시일', 'date'),
 'contract_status': ('계약 상태', 'text'),
}
_HOME_SAVINGS = re.compile(r'(?:내\s*)?(?:집|주택)\s*(?:을|를)?\s*(?:사고\s*싶(?!지\s*않)|사려면|사기\s*위해|마련하고\s*싶(?!지\s*않)|마련하려면)')
_SAVINGS_EXCLUSIONS = re.compile(r'정책|지원금|대출|전세|월세|해지|갈아타|비교|기존\s*상품|가입\s*중|여러\s*목표|두\s*목표')


def home_savings_purpose(question):
    """Recognise an explicitly stated home-saving goal, never its price or date."""
    return _HOME_SAVINGS.search(question or '')


ALIASES = {
 'monthly_savings_krw':'monthly_contribution_krw','monthly_saving_krw':'monthly_contribution_krw',
 'monthly_savings_amount_krw':'monthly_contribution_krw','monthly_saving_amount_krw':'monthly_contribution_krw',
 'monthly_savings_capacity_krw':'monthly_contribution_krw','monthly_budget_krw':'monthly_contribution_krw',
 'monthly_savings_amount':'monthly_contribution_krw','monthly_saving_amount':'monthly_contribution_krw',
 'monthly_contribution':'monthly_contribution_krw','saving_period_months':'term_months','savings_period_months':'term_months',
 'savings_term_months':'term_months','desired_term_months':'term_months','saving_period':'term_months',
 'savings_period':'term_months','deposit_term_months':'term_months','deposit_period_months':'term_months',
 'initial_goal_assets_krw':'initial_savings_krw','initial_assets_krw':'initial_savings_krw',
 'emergency_fund_krw':'emergency_reserve_krw','emergency_fund_amount_krw':'emergency_reserve_krw',
 'deposit_amount_krw':'deposit_principal_krw','housing_deposit_krw':'jeonse_deposit_krw',
 'self_funding_krw':'own_funds_krw','own_capital_krw':'own_funds_krw','employment_months':'tenure_months',
 'monthly_remuneration_krw':'monthly_average_remuneration_krw','basic_profile.age':'age',
}


# A server-issued question whose answer is one complete sentence of the request.
RESTATEMENTS = {'profile_update_statement': '프로필 저장 요청 전체',
                'intended_subject': '상담 대상과 조건을 포함한 요청 전체'}


def canonical(field):
    return ALIASES.get(field,field)


def field_info(field):
    key=canonical(field)
    if key in RESTATEMENTS:
        return (RESTATEMENTS[key], 'text')
    if key in FIELDS: return FIELDS[key]
    if key in CHOICES: return (label_for(key),'choice')
    label=label_for(field)
    last=key.rsplit('.',1)[-1]
    if last.endswith('_krw'): return (label,'money')
    if last.endswith('_months') or last=='months': return (label,'months')
    if last in {'owns_home','has_regular_income'}: return (label,'bool')
    if last in {'birth_date','target_date'} or last.endswith('_date'): return (label,'date')
    if last in {'age','household_size'}: return (label,'age')
    if last.endswith('_pct'): return (label,'rate')
    if last in {'holdings','liabilities','policy_benefits','goals'}: return (label,'unsupported')
    return (label,'text')


def checked_answer(field, value):
    """Accept explicit user-reported UI values. Never accept caller State, refs or objects."""
    _,kind=field_info(field)
    if kind=='money':
        if isinstance(value,str):
            value=plain_money(value)
            if isinstance(value,str): value=parse_money(value) if not value.isdecimal() else int(value)
        if type(value) is int and 0<=value<=MONEY_MAX: return value
    elif kind=='months':
        if isinstance(value,str): value=parse_duration(value) if not value.isdecimal() else int(value)
        if type(value) is int and 1<=value<=600: return value
    elif kind=='age':
        if isinstance(value,str) and value.isdecimal(): value=int(value)
        if type(value) is int and 0<=value<=120: return value
    elif kind=='rate':
        if isinstance(value,str):
            try: value=float(value.strip().removesuffix('%'))
            except ValueError: value=None
        if type(value) in (int,float) and 0<=value<=100: return value
    elif kind=='bool':
        if type(value) is bool: return value
        if isinstance(value,str) and value.lower() in ('true','false'): return value.lower()=='true'
    elif kind=='date':
        if isinstance(value,str):
            try: return date.fromisoformat(value).isoformat()
            except ValueError: pass
    elif kind=='choice':
        code=choice_code(canonical(field),value)
        if code is not None: return code
    elif kind=='text':
        if isinstance(value,str) and 0<len(value.strip())<=500 and '\x00' not in value: return value.strip()
    raise ValueError('INVALID_CLARIFICATION_VALUE')


def _fact(value,quote,turn_id):
    return {'value':value,'quote':quote,'source':'user_reported','source_turn_id':turn_id}


def _unique_matches(text, pattern, parser):
    matches=[]
    for m in re.finditer(pattern,text,flags=re.I):
        quote=m.group('v'); val=parser(quote)
        if val is not None: matches.append((val,quote))
    vals={v for v,_ in matches}
    return matches[0] if len(vals)==1 else None


_MONTHLY_AMOUNT = re.compile(
    rf'(?:{MONTHLY}\s*(?:최대\s*)?(?P<before>{MONEY})\s*(?:씩|까지|을|를|정도|으로)?'
    rf'|(?P<after>{MONEY})\s*(?:씩|을|를)?\s*(?:매달|매월|한\s*달에))'
    r'\s*(?=저축|납입|적금|모으|넣|(?:부)을|\d+\s*(?:년|개월|달)\s*(?:동안|간|짜리)?\s*(?:저축|납입|적금|모으)|\d+\s*(?:년|개월|달)\s*동안|더\s*저축)'
)


def _monthly_input(text):
    """Keep the original span. Defer revisions and conflicting roles to semantic intake."""
    found = {}
    for match in _MONTHLY_AMOUNT.finditer(text):
        quote = match['before'] or match['after']
        tail = re.split(r'(?<!\d)\.|\.(?!\d)|[!?;。\n]', text[match.end():], maxsplit=1)[0]
        if (re.search(rf'{MONEY}\s*(?:으?로\s*(?:바꿔|바꿨|바꾸|줄|늘|변경|수정)|만\s*(?:넣|저축|납입))', tail)
                and re.search(r'하다가|하려다|부담|대신|바꿔|바꿨|바꾸|변경|수정', tail)):
            return None
        found[parse_money(quote)] = quote
    return next(iter(found.items())) if len(found) == 1 and None not in found else None


def extract_inputs(text, turn_id):
    """Only explicitly labelled single values. Do not treat every number as a profile field."""
    if not isinstance(text,str) or len(text)>6000: return {}
    if re.search(r'(?:저축|납입|적립|예치|모으)(?:을|를|은|는)?\s*(?:하지|못|안\s*할|안\s*해)',text) or unsafe_statement(text, r'아니라|아닌데|말고'): return {}
    # Do not seed someone else's number as a trusted session answer.
    if re.search(OTHER_OWNER, text):
        text = literal_clauses(text, reject=lambda part: re.search(OTHER_OWNER, part) and re.search(r'\d', part))
    patterns={
      # "12개월 동안 모으기" and the bare "12개월 적금" both state the term of that saving.
      'term_months': (SAVING_TERM,parse_duration),
      'initial_savings_krw': (rf'(?:지금\s*)?(?:모아둔|모은|기존\s*저축)\s*(?:돈|금액|액)?\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',parse_money),
      'deposit_total_krw': (DEPOSIT_TOTAL,parse_money),
      'emergency_reserve_krw': (rf'(?:비상금(?:으로|은|을)?\s*(?P<v>{MONEY}))',parse_money),
      'deposit_principal_krw': (rf'(?:나머지|예치할\s*돈|예금할\s*돈)\s*(?P<v>{MONEY})',parse_money),
      'jeonse_deposit_krw': (rf'전세\s*보증금(?:이|은|은요|을)?\s*(?P<v>{MONEY})',parse_money),
      'own_funds_krw': (OWN_FUNDS,parse_money),
      'tenure_months': (rf'(?:취업한\s*지|입사한\s*지|근속기간(?:은|이)?)\s*(?P<v>{DURATION})',parse_duration),
      'monthly_average_remuneration_krw': (rf'월\s*평균\s*보수액(?:은|이)?\s*(?P<v>{MONEY})',parse_money),
      'age': (r'(?<!\d)(?P<v>\d{1,3})\s*(?:살|세)(?!\d)',lambda x:int(x) if 0<=int(x)<=120 else None),
    }
    out={key: _fact(value, quote, turn_id) for key, (value, quote) in parse_monthly_savings_shorthand(text).items()}
    if monthly := _monthly_input(text):
        out['monthly_contribution_krw'] = _fact(*monthly, turn_id)
    funds = personal_funding_text(text)
    for key,(pattern,parser) in patterns.items():
        source = funds if key in ('deposit_total_krw','own_funds_krw') else text
        pair=_unique_matches(source,pattern,parser)
        if pair: out[key]=_fact(pair[0],pair[1],turn_id)
    self_age = _unique_matches(text, _SELF_AGE.pattern, int)
    if self_age and self_age[0] <= 120:
        out['age'] = {**_fact(*self_age, turn_id), 'self_reported': True}
    residences = {(match['sido'], match['sigungu']) for match in _RESIDENCE.finditer(text)}
    if len(residences) == 1:
        sido, sigungu = residences.pop()
        out['region_sido'] = _fact(sido, sido, turn_id)
        if sigungu:
            out['region_sigungu'] = _fact(sigungu, sigungu, turn_id)
    elif not residences:
        districts = {match['sigungu'] for match in _DISTRICT_ONLY.finditer(text)}
        if len(districts) == 1:
            sigungu = districts.pop()
            out['region_sigungu'] = _fact(sigungu, sigungu, turn_id)
    household = _unique_matches(text, _HOUSEHOLD.pattern, int)
    if household:
        out['household_size'] = _fact(*household, turn_id)
    # Contextual amount when the user explicitly wants liquid funds preserved.
    liquid=_unique_matches(text,rf'(?P<v>{MONEY})\s*(?:정도)?(?:는|은|을)?\s*(?:언제든|언제라도|필요할\s*때)\s*(?:꺼낼|찾을|인출|사용)',parse_money)
    if liquid and 'emergency_reserve_krw' not in out: out['emergency_reserve_krw']=_fact(*liquid,turn_id)
    zero=re.search(r'(?:지금\s*)?(?:모아둔|모은)\s*돈(?:은|이|는)?\s*(?:따로\s*)?(?:없어요|없습니다|없어)(?!\w)',text)
    if zero and 'initial_savings_krw' not in out: out['initial_savings_krw']=_fact(0,zero[0],turn_id)
    home = home_savings_purpose(text)
    if home:
        out['savings_purpose'] = _fact('주택 마련', home[0], turn_id)
    out = extend_inputs(text,turn_id,out)
    if guided_kind(text) == 'savings' and (bound := initial_bound(text)):
        amount, amount_quote, months, period = bound
        if amount is not None:
            out['monthly_contribution_krw'] = _fact(amount, amount_quote, turn_id)
        # A range is not an exact term, even when its last endpoint precedes 적금.
        out.pop('term_months', None)
        if months is not None:
            out['term_months'] = _fact(months, period, turn_id)
    return out


def guided_kind(question):
    """Narrow first-turn intake. Not a keyword router for arbitrary recommendations."""
    q=re.sub(r'\s+','',question or '').rstrip('?!。')
    # Fully match only conventional, one-goal first questions. Anything else stays advanced.
    savings=(r'(?:(?:취업한지얼마안됐는데|사회초년생인데|직장인인데)[,.]?)?'
             r'(?:(?:앞으로)?목돈을(?:좀)?모으고싶(?:어요|습니다|어)[,.]?)?'
             r'(?:저한테|제게|나에게|내게|제상황에|내상황에)?(?:맞는|적합한)?'
             r'(?:적금상품|적금)(?:을|를|좀)?추천(?:해줄수있나요|해줄수있을까요|해주세요|해줘|해주실수있나요|받고싶어요)')
    if re.fullmatch(savings,q): return 'savings'
    if not _SAVINGS_EXCLUSIONS.search(question or '') and (
        home_savings_purpose(question) or re.search(r'적금\s*(?:상품\s*)?(?:을|를|좀)?\s*추천', question or '')
    ):
        return 'savings'
    # Funds are explicit; the actual amount is extracted from the original sentence.
    deposit=(r'(?:취업하고)?(?:조금씩)?모아서[\d,]+(?:\.\d+)?(?:억|천만|백만|십만|만|천)?원(?:정도가)?생겼어요[,.]?'
             r'(?:당분간쓸계획은없는데[,.]?)?(?:그냥통장에두기보다)?(?:정기)?예금에넣는게좋을까요')
    if re.fullmatch(deposit,q): return 'deposit'
    return None


def collect_context(previous, question, turn_id, *, first=False, resume=False):
    old=deepcopy(previous or {}) if resume else {}
    facts=deepcopy(old.get('facts') or {})
    fresh=extract_inputs(question,turn_id)
    # A later explicit correction is a new user report. Preserve source turn for each value.
    facts.update(fresh)
    route=old.get('guided_kind') if resume else guided_kind(question) if first else None
    if resume and re.search(r'해지|갈아타|대출|청년\s*정책|지원금|비교해|다른\s*상품|말고|취소|저장해|등록해|아니라|아닌데|(?:저축|납입|적립|예치)(?:을|를)?\s*(?:하지|못)',question): route=None
    context={'facts':facts,'guided_kind':route,
             'original_query':old.get('original_query') or question,
             'latest_user_message':question if actual_text(question) else ''}
    derive_deposit(context,turn_id)
    return context


def values(context):
    return {k:v['value'] for k,v in (context or {}).get('facts',{}).items() if isinstance(v,dict) and 'value' in v}


def _answer_natural(field, text, fresh, *, single=False):
    key=canonical(field)
    if key in fresh: return fresh[key]['value']
    _,kind=field_info(field)
    # Single-field replies can be a bare, unambiguous amount/duration/date/boolean.
    q=text.strip().rstrip('!.?')
    if single:
        if kind=='money':
            p=re.fullmatch(rf'(?P<v>{MONEY})(?:\s*씩)?(?:\s*(?:이에요|입니다|이요|요))?',q)
            if p: return parse_money(p['v'])
            if re.fullmatch(r'(?:없어요|없습니다|없어|0원)',q): return 0
        elif kind=='months':
            p=re.fullmatch(rf'(?P<v>{DURATION})(?:\s*(?:동안|이에요|입니다|이요|요))*',q)
            if p: return parse_duration(p['v'])
        elif kind=='bool':
            if q in ('네','예','맞아요','있어요','있습니다'): return True
            if q in ('아니요','없어요','없습니다'): return False
        elif kind=='date':
            try: return checked_answer(field,q)
            except ValueError: pass
        elif kind=='choice':
            return choice_code(key,q) if len(q)<=40 else None
        elif kind=='age':
            p=re.fullmatch(r'(\d{1,3})\s*(?:살|세)?(?:이에요|입니다)?',q)
            if p:
                try:return checked_answer(field,int(p[1]))
                except ValueError:pass
    return None


def resolve_questions(pending, context, question, turn_id, explicit=None, previous_partial=None, *, budget=None, scenario_state=None):
    return resolve_intake(pending, context, question, turn_id, explicit, previous_partial, budget=budget, scenario_state=scenario_state)

def guided_questions(kind, context):
    v=values(context)
    required={'savings':('monthly_contribution_krw','term_months'),
              'deposit':('deposit_total_krw','emergency_reserve_krw','term_months')}.get(kind,())
    prompts={'monthly_contribution_krw':'매달 얼마까지 저축할 수 있으신가요?',
             'term_months':'몇 개월 또는 몇 년 동안 저축하거나 예치할 계획인가요?',
             'deposit_total_krw':'예금에 활용할 전체 보유자금은 얼마인가요?',
             'emergency_reserve_krw':'언제든 사용할 수 있도록 별도로 남겨둘 금액은 얼마인가요?'}
    return [{'question':prompts[k],'fields':[k],'target':'supervisor'} for k in required if k not in v]


def guided_plan(kind,context):
    """A server-built single-strategy DAG; still passes legacy plan validation."""
    missing=guided_questions(kind,context)
    v=values(context)
    purpose = ('주택 마련을 위한 맞춤 적금 상담' if v.get('savings_purpose') == '주택 마련'
               else '목돈 마련을 위한 맞춤 적금 상담') if kind == 'savings' else '비상금과 예치자금을 분리한 정기예금 상담'
    intent={'purpose':purpose,'operation':'new','analysis_mode':'candidate_compare'}
    if missing:
        return {'kind':'ask_user','reason':'상담에 필요한 사용자 조건을 확인','intent':intent,'pending_input':missing}
    if kind=='deposit':
        p=v['deposit_total_krw']-v['emergency_reserve_krw']
        if p<=0 or ('deposit_principal_krw' in v and v['deposit_principal_krw']!=p):
            # Do not silently choose a contradictory allocation or claim no liquid funds.
            return None
        amount=p
    else:
        amount=v['monthly_contribution_krw']
        if amount<=0: return None
    term=v['term_months']
    minimum = kind == 'savings' and minimum_requested(context['facts'])
    spec={'mode':'recommendations','product_types':[kind], 'filters':[{'field':'term_months','op':'gte' if minimum else 'eq','value':term}],
          'requested_limit':3,'review_focus':['가입 대상과 우대조건 확인; 확인되지 않은 조건은 조건부로 표시',
             ('월 납입액' if kind=='savings' else '예치금액')+f' {amount}원에 대한 가입 한도 확인']}
    decision = {'kind':'submit_plan','reason':'사용자 확인 조건에 맞는 단일 상품 추천 및 계산','intent':intent,
            'execution_plan':{'tasks':[
             {'task_id':'guided_product','agent':'product','objective':'요청한 기간 및 납입/예치금액에 맞는 후보를 검토하고 미확인 자격을 조건부로 표시','depends_on':[],'scenario_id':None,'search_spec':spec},
             {'task_id':'guided_principal','agent':'fund','objective':'사용자가 확인한 금액과 기간으로 원금 또는 비상금 분리액을 계산','depends_on':[],'scenario_id':None},
             {'task_id':'guided_interest','agent':'fund','objective':'배정된 단일 후보의 공시 기본금리 옵션으로 조건부 세전·세후 예상액 계산; 실제 적용금리와 과세 조건을 보장하지 않음','depends_on':['guided_product'],'scenario_id':None,'candidate_source_task_id':'guided_product'}]}}

    if minimum:
        tasks = decision['execution_plan']['tasks']
        tasks[:] = [task for task in tasks if task['task_id'] != 'guided_principal']
        tasks[0]['objective'] += f' 최소 {term}개월 이상인 적금만 검색'
    return decision


def task_inputs(context,task,scenario_state):
    """Common intake only for unbranched consultations. Branch-specific values must
    be in the selected branch's explicit assumptions, overrides, or resolved answers.
    Never broadcast ambiguous parsed figures across scenarios or common facts tasks.
    """
    if task.get('scenario_id') is not None or (scenario_state or {}).get('scenarios'): return {}
    from agent.consultation.template_inputs import bound_facts
    bound=bound_facts(context,task)
    return deepcopy((context or {}).get('facts') or {}) if bound is None else bound


def scoped_question(task,scenario_state,latest):
    return task['objective'] if (scenario_state or {}).get('scenarios') else latest


def answered_common_values(pending):
    """Typed answers to the server's own questions that belong to every branch."""
    out={}
    for q in pending or []:
        if (q.get('status')!='resolved' or q.get('target')!='supervisor' or q.get('scenario_id') is not None
                or not isinstance(q.get('answers'),dict)):continue
        for field,value in q['answers'].items():
            kind=field_info(field)[1]
            if kind in ('money','months','rate') and type(value) in (int,float):out.setdefault(kind,set()).add(Decimal(str(value)))
    return out


def scoped_quotes(task,scenario_state,messages,pending=None):
    """A scenario task sees only numeric phrases in its own objective that are also
    present in actual human messages, or that restate the user's typed answer to a
    common question. The LLM-generated objective alone is not proof.
    All branch assumptions remain available separately in profile_view.
    """
    texts=[]
    for msg in messages or []:
        role=msg.get('type',msg.get('role')) if isinstance(msg,dict) else getattr(msg,'type',None)
        text=msg.get('content') if isinstance(msg,dict) else getattr(msg,'content',None)
        if role in ('human','user') and isinstance(text,str): texts.append(text)
    if not (scenario_state or {}).get('scenarios'): return texts[-8:]
    source=task['objective']; candidates=[]
    answered=answered_common_values(pending)
    patterns=((MONEY,parse_money,'money'),(DURATION,parse_duration,'months'),(r'(?<![\d.])\d+(?:\.\d+)?\s*%',lambda x:Decimal(x.rstrip('%').strip()),'rate'),(r'(?<!\d)\d+\s*회',lambda x:int(x[:-1].strip()),None))
    for pattern,parser,kind in patterns:
        scoped={parser(m[0]) for m in re.finditer(pattern,source)}-{None}
        said=set()
        for t in texts:
            for m in re.finditer(pattern,t):
                if parser(m[0]) in scoped:candidates.append(m[0]);said.add(parser(m[0]))
        # A typed answer has no wording of its own; the server's phrase stands for it.
        candidates+=[m[0] for m in re.finditer(pattern,source)
                     if parser(m[0]) not in said and parser(m[0]) in answered.get(kind,())]
    return list(dict.fromkeys(candidates))[:32]


def validate_dispatch_scope(task, plan, upstream, scenario_state):
    """Second boundary after DAG validation. A common task can read facts only."""
    branches=(scenario_state or {}).get('scenarios') or []
    sid=task.get('scenario_id'); ids={b['id'] for b in branches}
    if sid is not None and sid not in ids: raise ValueError('UNKNOWN_SCENARIO')
    if branches and sid is None:
        spec=task.get('search_spec') or {}
        if task.get('agent') not in ('product','policy') or spec.get('mode')!='facts' or spec.get('semantic_query') or not spec.get('targets'):
            raise ValueError('COMMON_TASK_NOT_INVARIANT_FACTS')
        if any(str(x.get('kind','')).startswith(('holding','liability','enrollment')) for x in spec.get('targets',[])):
            raise ValueError('COMMON_TASK_NOT_PUBLIC_FACTS')
    by_id={t['task_id']:t for t in plan.get('tasks',[])}
    for tid,out in upstream.items():
        parent=by_id.get(tid)
        if tid not in task.get('depends_on',[]) or not parent or out.get('scenario_id')!=parent.get('scenario_id') or parent.get('scenario_id') not in (None,sid):
            raise ValueError('CROSS_SCENARIO_UPSTREAM')
        if branches and parent.get('scenario_id') is None:
            spec=parent.get('search_spec') or {}
            if parent.get('agent') not in ('product','policy') or spec.get('mode')!='facts' or spec.get('semantic_query') or not spec.get('targets'):
                raise ValueError('COMMON_UPSTREAM_NOT_INVARIANT_FACTS')


def scoped_answers(state,task,existing):
    # Keep legacy task-keyed resolved answers; add only exact task/branch scope.
    out=deepcopy(existing)
    for q in state.get('pending_input') or []:
        if q.get('status')!='resolved' or not isinstance(q.get('answers'),dict):continue
        if q.get('target') in ('supervisor','profile') and q.get('scenario_id')==task.get('scenario_id'):
            out[q['id']]=deepcopy(q['answers'])
    return out
