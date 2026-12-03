"""Server-owned, per-consultation inputs. Values are user reports, not DB records.
Only unambiguous explicit expressions are parsed here. No financial recommendation,
no guessed age/income, and no implicit write. Unknown fields go through an explicit
clarification response rather than a repeat Profile/Memory lookup.
"""
from __future__ import annotations
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re
from datetime import date

MONEY_MAX = 10**15
AMOUNT = r'(?<![\d.,])(?:\d[\d,]*(?:\.\d+)?)(?:\s*(?:억|천만|백만|십만|만|천|백|십))?\s*원'
# Also accept the common compound Korean expression (1억 5천만 원).
MONEY = rf'(?:(?:\d[\d,]*(?:\.\d+)?)\s*억\s*(?:\d[\d,]*(?:\.\d+)?)\s*(?:천만|백만|십만|만|천|백|십)\s*원|{AMOUNT})'
DURATION = r'(?<![\d.])\d{1,3}\s*(?:개월|년|달)'
UNITS = {'':1,'억':10**8,'천만':10**7,'백만':10**6,'십만':10**5,'만':10**4,'천':1000,'백':100,'십':10}


def parse_money(text):
    if not isinstance(text,str): return None
    if ',' in text and any(not re.fullmatch(r'\d{1,3}(?:,\d{3})+', m.group()) for m in re.finditer(r'[0-9,]*,[0-9,]*',text)): return None
    q=re.sub(r'[\s,]','',text)
    compound=re.fullmatch(r'(\d+(?:\.\d+)?)억(\d+(?:\.\d+)?)(천만|백만|십만|만|천|백|십)원',q)
    simple=re.fullmatch(r'(\d+(?:\.\d+)?)(억|천만|백만|십만|만|천|백|십)?원',q)
    try:
        if compound: n=Decimal(compound[1])*10**8+Decimal(compound[2])*UNITS[compound[3]]
        elif simple: n=Decimal(simple[1])*UNITS[simple[2] or '']
        else: return None
        return int(n) if 0<=n<=MONEY_MAX and n==n.to_integral_value() else None
    except (InvalidOperation,ValueError): return None


def parse_duration(text):
    if not isinstance(text,str): return None
    m=re.fullmatch(r'\s*(\d{1,3})\s*(개월|년|달)\s*',text)
    if not m: return None
    n=int(m[1])*(12 if m[2]=='년' else 1)
    return n if 1<=n<=600 else None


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


def canonical(field):
    return ALIASES.get(field,field)


def field_info(field):
    key=canonical(field)
    if key in FIELDS: return FIELDS[key]
    last=key.rsplit('.',1)[-1]
    if last.endswith('_krw'): return (field,'money')
    if last.endswith('_months') or last=='months': return (field,'months')
    if last in {'owns_home','has_regular_income'}: return (field,'bool')
    if last in {'birth_date','target_date'} or last.endswith('_date'): return (field,'date')
    if last in {'age','household_size'}: return (field,'age')
    if last.endswith('_pct'): return (field,'rate')
    if last in {'holdings','liabilities','policy_benefits','goals'}: return (field,'unsupported')
    return (field,'text')


def checked_answer(field, value):
    """Accept explicit user-reported UI values. Never accept caller State, refs or objects."""
    _,kind=field_info(field)
    if kind=='money':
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


def extract_inputs(text, turn_id):
    """Only explicitly labelled single values. Do not treat every number as a profile field."""
    if not isinstance(text,str) or len(text)>6000: return {}
    if re.search(r'(?:저축|납입|적립|예치|모으)(?:을|를|은|는)?\s*(?:하지|못|안\s*할|안\s*해)|(?:아니라|아닌데|말고)',text): return {}
    patterns={
      'monthly_contribution_krw': (rf'(?:매달|매월|한\s*달에|월)\s*(?:최대\s*)?(?P<v>{MONEY})\s*(?:씩|까지|을|를|정도)?\s*(?=저축|납입|적금|모으|\d+\s*(?:년|개월|달)\s*동안|더\s*저축)',parse_money),
      'term_months': (rf'(?P<v>{DURATION})\s*(?:동안|짜리|만기)(?=\s*(?:모으|저축|예치|적금|예금|납입|사용|쓸|은|는|의|$))',parse_duration),
      'initial_savings_krw': (rf'(?:지금\s*)?(?:모아둔|모은|기존\s*저축)\s*(?:돈|금액|액)?\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',parse_money),
      'deposit_total_krw': (rf'(?:보유자금|보유한\s*돈|모아서|모아\s*둔\s*돈)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})\s*(?:정도)?',parse_money),
      'emergency_reserve_krw': (rf'(?:비상금(?:으로|은|을)?\s*(?P<v>{MONEY}))',parse_money),
      'deposit_principal_krw': (rf'(?:나머지|예치할\s*돈|예금할\s*돈)\s*(?P<v>{MONEY})',parse_money),
      'jeonse_deposit_krw': (rf'전세\s*보증금(?:이|은|은요|을)?\s*(?P<v>{MONEY})',parse_money),
      'own_funds_krw': (rf'(?:자기자금|전세에\s*쓸\s*돈)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',parse_money),
      'tenure_months': (rf'(?:취업한\s*지|입사한\s*지|근속기간(?:은|이)?)\s*(?P<v>{DURATION})',parse_duration),
      'monthly_average_remuneration_krw': (rf'월\s*평균\s*보수액(?:은|이)?\s*(?P<v>{MONEY})',parse_money),
      'age': (r'(?<!\d)(?P<v>\d{1,3})\s*(?:살|세)(?!\d)',lambda x:int(x) if 0<=int(x)<=120 else None),
    }
    out={}
    for key,(pattern,parser) in patterns.items():
        pair=_unique_matches(text,pattern,parser)
        if pair: out[key]=_fact(pair[0],pair[1],turn_id)
    # Contextual amount when the user explicitly wants liquid funds preserved.
    liquid=_unique_matches(text,rf'(?P<v>{MONEY})\s*(?:정도)?(?:는|은|을)?\s*(?:언제든|언제라도|필요할\s*때)\s*(?:꺼낼|찾을|인출|사용)',parse_money)
    if liquid and 'emergency_reserve_krw' not in out: out['emergency_reserve_krw']=_fact(*liquid,turn_id)
    zero=re.search(r'(?:지금\s*)?(?:모아둔|모은)\s*돈(?:은|이|는)?\s*(?:따로\s*)?(?:없어요|없습니다|없어)(?!\w)',text)
    if zero and 'initial_savings_krw' not in out: out['initial_savings_krw']=_fact(0,zero[0],turn_id)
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
    return {'facts':facts,'guided_kind':route}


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
            p=re.fullmatch(rf'(?P<v>{MONEY})(?:\s*(?:정도|씩))?(?:\s*(?:이에요|입니다|이요|요))?',q)
            if p: return parse_money(p['v'])
            if re.fullmatch(r'(?:없어요|없습니다|없어|0원)',q): return 0
        elif kind=='months':
            p=re.fullmatch(rf'(?P<v>{DURATION})(?:\s*(?:동안|정도|이에요|입니다|이요|요))*',q)
            if p: return parse_duration(p['v'])
        elif kind=='bool':
            if q in ('네','예','맞아요','있어요','있습니다'): return True
            if q in ('아니요','없어요','없습니다'): return False
        elif kind=='date':
            try: return checked_answer(field,q)
            except ValueError: pass
        elif kind=='age':
            p=re.fullmatch(r'(\d{1,3})\s*(?:살|세)?(?:이에요|입니다)?',q)
            if p:
                try:return checked_answer(field,int(p[1]))
                except ValueError:pass
    return None


def resolve_questions(pending, context, question, turn_id, explicit=None, previous_partial=None):
    """Return new validated answer map and partial cache, never mutate questions.
    The existing Supervisor resolve_validated_answers applies exact field sets.
    Explicit values only for currently issued question IDs; no caller-owned refs.
    """
    rows=[q for q in pending or [] if q.get('status')=='pending']
    explicit=explicit or {}; partial=deepcopy(previous_partial or {})
    ids={q['id'] for q in rows}
    if set(explicit)-ids: raise ValueError('UNKNOWN_PENDING_QUESTION')
    fresh=extract_inputs(question,turn_id)
    all_fields=sum(len(q['fields']) for q in rows)
    done={}
    for q in rows:
        qid=q['id']; fields=q['fields']; sent=explicit.get(qid,{})
        if not isinstance(sent,dict) or set(sent)-set(fields): raise ValueError('INVALID_QUESTION_FIELDS')
        saved=partial.setdefault(qid,{})
        for f in fields:
            if f in sent: value=checked_answer(f,sent[f])
            else: value=_answer_natural(f,question,fresh,single=all_fields==1)
            if value is None: continue
            value=checked_answer(f,value)
            saved[f]=value
            # Only common supervisor questions become consultation inputs. Branch/task
            # answers stay in their exact pending scope and are dispatched separately.
            if q.get('scenario_id') is None and q.get('target')=='supervisor' and canonical(f) in FIELDS:
                context['facts'][canonical(f)]=_fact(value,question[:500],turn_id)
        if set(saved)==set(fields): done[qid]=deepcopy(saved)
    return done,{qid:v for qid,v in partial.items() if qid in ids and qid not in done}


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
    intent={'purpose':'목돈 마련을 위한 맞춤 적금 상담' if kind=='savings' else '비상금과 예치자금을 분리한 정기예금 상담','operation':'new'}
    if missing:
        return {'kind':'ask_user','reason':'상담에 필요한 사용자 조건을 확인','intent':intent,'pending_input':missing}
    v=values(context)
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
    spec={'mode':'recommendations','product_types':[kind], 'filters':[{'field':'term_months','op':'eq','value':term}],
          'requested_limit':3,'review_focus':['가입 대상과 우대조건 확인; 확인되지 않은 조건은 조건부로 표시',
             ('월 납입액' if kind=='savings' else '예치금액')+f' {amount}원에 대한 가입 한도 확인']}
    return {'kind':'submit_plan','reason':'사용자 확인 조건에 맞는 단일 상품 추천 및 계산','intent':intent,
            'execution_plan':{'tasks':[
             {'task_id':'guided_product','agent':'product','objective':'요청한 기간 및 납입/예치금액에 맞는 후보를 검토하고 미확인 자격을 조건부로 표시','depends_on':[],'scenario_id':None,'search_spec':spec},
             {'task_id':'guided_principal','agent':'fund','objective':'사용자가 확인한 금액과 기간으로 원금 또는 비상금 분리액을 계산','depends_on':[],'scenario_id':None},
             {'task_id':'guided_interest','agent':'fund','objective':'검증된 후보 하나의 기본금리 옵션으로 조건부 세전 이자 및 만기 예상액 계산; 우대금리를 보장하지 않음','depends_on':['guided_product'],'scenario_id':None}]}}


def task_inputs(context,task,scenario_state):
    """Common intake only for unbranched consultations. Branch-specific values must
    be in the selected branch's explicit assumptions, overrides, or resolved answers.
    Never broadcast ambiguous parsed figures across scenarios or common facts tasks.
    """
    if task.get('scenario_id') is not None or (scenario_state or {}).get('scenarios'): return {}
    return deepcopy((context or {}).get('facts') or {})


def scoped_question(task,scenario_state,latest):
    return task['objective'] if (scenario_state or {}).get('scenarios') else latest


def scoped_quotes(task,scenario_state,messages):
    """A scenario task sees only numeric phrases in its own objective that are also
    present in actual human messages. The LLM-generated objective alone is not proof.
    All branch assumptions remain available separately in profile_view.
    """
    texts=[]
    for msg in messages or []:
        role=msg.get('type',msg.get('role')) if isinstance(msg,dict) else getattr(msg,'type',None)
        text=msg.get('content') if isinstance(msg,dict) else getattr(msg,'content',None)
        if role in ('human','user') and isinstance(text,str): texts.append(text)
    if not (scenario_state or {}).get('scenarios'): return texts[-8:]
    source=task['objective']; candidates=[]
    patterns=((MONEY,parse_money),(DURATION,parse_duration),(r'(?<![\d.])\d+(?:\.\d+)?\s*%',lambda x:Decimal(x.rstrip('%').strip())),(r'(?<!\d)\d+\s*회',lambda x:int(x[:-1].strip())))
    for pattern,parser in patterns:
        scoped={parser(m[0]) for m in re.finditer(pattern,source)}-{None}
        for t in texts:
            for m in re.finditer(pattern,t):
                if parser(m[0]) in scoped:candidates.append(m[0])
    return list(dict.fromkeys(candidates))[:32]


def validate_dispatch_scope(task, plan, upstream, scenario_state):
    """Second boundary after DAG validation. A common task can read facts only."""
    branches=(scenario_state or {}).get('scenarios') or []
    sid=task.get('scenario_id'); ids={b['id'] for b in branches}
    if sid is not None and sid not in ids: raise ValueError('UNKNOWN_SCENARIO')
    if branches and sid is None:
        spec=task.get('search_spec') or {}
        if task.get('agent') not in ('product','policy') or spec.get('mode')!='facts' or spec.get('semantic_query'):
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
            if parent.get('agent') not in ('product','policy') or spec.get('mode')!='facts' or spec.get('semantic_query'):
                raise ValueError('COMMON_UPSTREAM_NOT_INVARIANT_FACTS')


def scoped_answers(state,task,existing):
    # Keep legacy task-keyed resolved answers; add only exact task/branch scope.
    out=deepcopy(existing)
    for q in state.get('pending_input') or []:
        if q.get('status')!='resolved' or not isinstance(q.get('answers'),dict):continue
        if q.get('target') in ('supervisor','profile') and q.get('scenario_id')==task.get('scenario_id'):
            out[q['id']]=deepcopy(q['answers'])
    return out
