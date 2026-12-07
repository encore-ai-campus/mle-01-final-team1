"""Conservative explicit input extraction for standalone preview. No inferred rates."""
import re
from decimal import Decimal, InvalidOperation
from typing import Any

MONEY = r'(?:\d[\d,]*(?:\.\d+)?\s*억\s*\d[\d,]*(?:\.\d+)?\s*(?:천만|백만|십만|만|천)\s*원|\d[\d,]*(?:\.\d+)?\s*(?:억|천만|백만|십만|만|천|백|십)?\s*원)'
DURATION = r'\d{1,3}\s*(?:개월|년|달)'
UNITS = {'':1,'억':10**8,'천만':10**7,'백만':10**6,'십만':10**5,'만':10**4,'천':1000,'백':100,'십':10}

def money(text):
    s=re.sub(r'\s','',text).removesuffix('원'); total=Decimal(0)
    parts=list(re.finditer(r'(\d[\d,]*(?:\.\d+)?)(억|천만|백만|십만|만|천|백|십)?',s))
    if not parts or ''.join(m[0] for m in parts)!=s:return None
    try:
        for m in parts:
            if ',' in m[1] and not re.fullmatch(r'\d{1,3}(?:,\d{3})+(?:\.\d+)?',m[1]):return None
            total+=Decimal(m[1].replace(',',''))*UNITS[m[2] or '']
        return int(total) if 0<=total<=10**15 and total==total.to_integral_value() else None
    except (InvalidOperation,ValueError):return None

def months(text):
    m=re.fullmatch(r'(\d{1,3})\s*(년|개월|달)',text.strip())
    if not m:return None
    n=int(m[1])*(12 if m[2]=='년' else 1)
    return n if 1<=n<=600 else None

def fact(value, quote, source='user_reported'):
    return {'value':value,'quote':quote,'source':source}

def one(text, patterns, parser):
    if isinstance(patterns,str):patterns=[patterns]
    matches=[]
    for p in patterns:
        for m in re.finditer(p,text,re.I):
            v=parser(m['v'])
            if v is not None:matches.append((v,m['v']))
    if matches and all(x[0]==matches[0][0] for x in matches):return fact(*matches[0])
    return None

def goals_from(text):
    # A named goal, explicit deadline, and amount are required; no anonymous goal merging.
    label=r'[가-힣A-Za-z]{1,18}'
    found={}
    patterns=(rf'(?P<term>{DURATION})\s*(?:뒤|후|이내|안에|까지)\s*(?:에\s*)?(?P<label>{label}?)\s*(?:자금|비용|목표)?\s*(?:을\s*위해|를\s*위해|은|는|도|으로|을|를|이|가|:)?\s*(?P<amount>{MONEY})',
              rf'(?P<label>{label}?)\s*(?:자금|비용|목표)\s*(?:은|는|도|:)?\s*(?P<term>{DURATION})\s*(?:뒤|후|이내|안에|까지)\s*(?P<amount>{MONEY})',
              rf'(?P<label>{label}?)\s*(?:자금|비용|목표)\s*(?:은|는|도|:)?\s*(?P<amount>{MONEY})\s*(?:을|를)?\s*(?P<term>{DURATION})\s*(?:뒤|후|이내|안에|까지)')
    for pat in patterns:
        for m in re.finditer(pat,text):
            name=re.sub(r'(?:자금|비용|목표)$','',m['label']); a=money(m['amount']); t=months(m['term'])
            if not name or not a or not t:continue
            row={'label':name,'amount_krw':a,'term_months':t}
            if name in found and found[name]!=row:return []
            found[name]=row
    return list(found.values()) if len(found)<=6 else []

PATTERNS={
 'monthly_contribution_krw': (rf'(?:매달|매월|한\s*달에|월)\s*(?:최대\s*)?(?P<v>{MONEY})\s*(?:씩|까지|을|를|정도)?\s*(?=저축|납입|적금|모으|\d+\s*(?:년|개월|달)\s*동안)',money),
 'term_months': ([rf'(?P<v>{DURATION})\s*(?:동안|짜리|만기)(?=\s*(?:모으|저축|예치|적금|예금|납입|사용|쓸|은|는|의|이요|요|$))',rf'(?:예치\s*기간|저축\s*기간|희망\s*기간)\s*(?:은|는|이|가|:)?\s*(?P<v>{DURATION})'],months),
 'deposit_total_krw': (rf'(?:보유자금|보유한\s*돈|모아서|모아\s*둔\s*돈)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'emergency_reserve_krw': ([rf'비상금(?:으로|은|을)?\s*(?P<v>{MONEY})',rf'(?P<v>{MONEY})\s*(?:정도)?(?:는|은|을)?\s*(?:언제든|언제라도|필요할\s*때)\s*(?:꺼낼|찾을|인출|사용)'],money),
 'deposit_principal_krw': (rf'(?:나머지|예치할\s*돈|예금할\s*돈)\s*(?P<v>{MONEY})',money),
 'initial_savings_krw': (rf'(?:현재|지금)?\s*(?:모아둔|모은|초기|기존\s*저축)\s*(?:돈|자금|금액|액)?\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'jeonse_deposit_krw': (rf'전세\s*보증금(?:이|은|을)?\s*(?P<v>{MONEY})',money),
 'own_funds_krw': (rf'(?:자기자금|전세에\s*쓸\s*돈|모아둔\s*돈)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'loan_amount_krw': (rf'(?:필요한\s*대출액|대출\s*필요액)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'monthly_budget_krw': (rf'(?:매달|매월|월)\s*(?:최대\s*)?(?P<v>{MONEY})\s*(?:까지|씩|정도|을|를)?\s*(?:저축|모으|적립|저금|가능|여유)',money),
 'additional_monthly_krw': ([rf'(?:추가로|추가|별도로)\s*(?:매달|매월|월)?\s*(?P<v>{MONEY})\s*(?:씩|까지|정도|을|를)?\s*(?:더\s*)?(?:저축|납입|적금|모으|가능)',rf'(?:매달|매월|월)\s*(?P<v>{MONEY})\s*(?:씩|까지|정도|을|를)?\s*(?:더|추가로|추가)\s*(?:저축|납입|적금|모으|가능)'],money),
 'new_term_months': (rf'(?:추가|신규|새로운)\s*적금\s*(?:기간은?|은|는|:)?\s*(?P<v>{DURATION})',months),
 'contract_name': (r'(?:지금|현재|기존에?)\s+(?:가입한\s+)?(?P<v>[가-힣A-Za-z0-9 ._-]{2,50}?(?:적금|예금))\s*(?:에|을|를|은|는)(?=\s|$)',lambda x:x.strip()),
 'contract_principal_krw': (rf'(?:납입\s*원금|현재\s*원금|원금)\s*(?:은|는|이|가|:)?\s*(?P<v>{MONEY})',money),
 'contract_term_months': ([rf'(?:기존\s*)?(?:계약|약정|가입)\s*기간\s*(?:은|는|이|가|:)?\s*(?P<v>{DURATION})',rf'(?:원래\s*)?(?P<v>{DURATION})\s*짜리\s*(?:적금|예금)'],months),
 'contract_elapsed_months': ([rf'(?P<v>{DURATION})\s*(?:째|경과|동안\s*(?:납입|적립|넣|부었|붓))',rf'(?:가입한\s*지|납입한\s*지)\s*(?P<v>{DURATION})'],months),
 'contract_monthly_krw': (rf'(?:매달|매월|월)\s*(?P<v>{MONEY})\s*(?:씩|을|를)?\s*(?:\d+\s*(?:년|개월|달)\s*(?:째|동안)\s*)?(?:납입|적립|넣|부었|붓)',money),
 'contract_rate_pct': (r'(?:기존\s*|가입\s*당시\s*)?약정\s*금리\s*(?:는|은|가|:)?\s*(?:연\s*)?(?P<v>\d+(?:\.\d+)?)\s*%',float),
 'horizon_months': ([rf'(?:앞으로|향후)\s*(?P<v>{DURATION})\s*(?:뒤|후|동안)',rf'(?:비교|분석|재운용)\s*기간\s*(?:은|는|이|가|:)?\s*(?P<v>{DURATION})',rf'(?P<v>{DURATION})\s*(?:안에|이내)'],months),
 'loan_balance_krw': (rf'(?:남은\s*대출\s*원금|대출\s*잔액|잔여\s*원금)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'repayment_budget_krw': (rf'(?:상환할\s*돈|상환\s*자금|여유자금)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'target_amount_krw': (rf'(?:목표\s*금액|필요한\s*돈|목표액|급하게)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'age': (r'(?<!\d)(?P<v>\d{1,3})\s*(?:살|세)(?!\d)',lambda x:int(x) if 0<=int(x)<=120 else None),
}

def extract(text, template_id):
    out={}
    for field,(patterns,parser) in PATTERNS.items():
        value=one(text,patterns,parser)
        if value is not None:out[field]=value
    if template_id not in ('contract_switch','deposit_switch','maintain_and_add','policy_switch','contract_maturity'):
        out={k:v for k,v in out.items() if not k.startswith('contract_') and k not in ('additional_monthly_krw','new_term_months')}
    else:
        # Never reuse existing contributions/contract term as the new savings inputs.
        out.pop('monthly_contribution_krw',None);out.pop('term_months',None)
        # Isolate the existing contract sentence from an additional budget.
        existing=re.split(r'(?:추가로|별도로|신규\s*적금|새로운\s*상품)',text,maxsplit=1)[0]
        c=one(existing,*PATTERNS['contract_monthly_krw'])
        if c is not None:out['contract_monthly_krw']=c
        if template_id=='deposit_switch':out.pop('contract_monthly_krw',None)
    if re.search(r'(?:모아둔|모은|기존\s*저축)\s*(?:돈|자금|액)?\s*(?:은|는|이|가)?\s*(?:따로\s*)?(?:없어요|없습니다|없어|없고|없다)',text):out['initial_savings_krw']=fact(0,'기존 저축 없음')
    if template_id=='simple_calculation':
        amount=one(text,[rf'(?:원금|예치금|납입액|매달|매월|월)\s*(?:은|는|이|가|:)?\s*(?P<v>{MONEY})',rf'(?P<v>{MONEY})\s*(?:을|를|씩)?\s*(?=\d+\s*(?:개월|년|달)|예치|저축|납입)'],money)
        term=one(text,[rf'(?P<v>{DURATION})\s*(?:간|동안)?\s*(?=예치|저축|납입|만기|짜리)',rf'(?:기간|만기)\s*(?:은|는|이|가|:)?\s*(?P<v>{DURATION})'],months)
        rate=one(text,r'(?:연\s*|금리\s*(?:은|는|이|가|:)?\s*)(?P<v>\d+(?:\.\d+)?)\s*%',float)
        if amount:out['calculation_amount_krw']=amount
        if term:out['term_months']=term
        if rate:out['calculation_rate_pct']=rate
        if re.search(r'매달|매월|적금|월납입',text) and not re.search(r'예금|일시납',text):out['calculation_kind']=fact('savings','월납입 명시')
        elif re.search(r'예치|예금|일시납',text) and not re.search(r'매달|매월|적금',text):out['calculation_kind']=fact('deposit','예치/일시납 명시')
    if template_id=='multi_goal_planning':
        gs=goals_from(text)
        if len(gs)>=2:out['goals']=fact(gs,text)
        out.pop('term_months',None);out.pop('monthly_contribution_krw',None)
    elif template_id=='financial_goal':
        gs=goals_from(text)
        if len(gs)==1:
            out['target_amount_krw']=fact(gs[0]['amount_krw'],text);out['horizon_months']=fact(gs[0]['term_months'],text)
    # Prefer the shared strict calculation grammar, including the original numeric quotes.
    from ..node_planning.calculation_catalog import parse_calculation
    parsed=parse_calculation(text)
    if parsed and parsed[0]==template_id:out.update(parsed[1])
    from ..node_planning.lookup_catalog import parse_lookup
    lookup=parse_lookup(text)
    if lookup and lookup[0]==template_id:out.update(lookup[1])
    # Source-qualified profile claims; do not treat gross/unspecified income as net income.
    net=one(text,rf'(?:월\s*실수령액|세후\s*월급|세후\s*월\s*소득)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money)
    if net:out['financial_profile.monthly_net_income_krw']=net
    for key,pattern in [('basic_profile.region_sigungu',r'(?P<v>[가-힣]{1,10}(?:시|군|구))\s*(?:에\s*살|에\s*거주|에\s*사는|에\s*있)')]:
        v=one(text,pattern,lambda x:x)
        if v:out[key]=v
    if re.search(r'(?:기존\s*대출|대출)(?:은|는|이|가)?\s*없',text):out['financial_profile.liabilities']=fact([],'기존 대출 없음')
    if re.search(r'무주택|집(?:은|을)?\s*소유하고\s*있지\s*않',text):out['basic_profile.owns_home']=fact(False,'무주택 진술')
    return out

def check_value(req,value):
    if req.kind=='money':return type(value) is int and 0<=value<=10**15
    if req.kind=='months':return type(value) is int and 1<=value<=600
    if req.kind=='rate':return type(value) in (int,float) and 0<=value<=100
    if req.kind=='goals':return isinstance(value,list) and 2<=len(value)<=6 and len({x.get('label') for x in value if isinstance(x,dict)})==len(value) and all(isinstance(x,dict) and isinstance(x.get('label'),str) and bool(x['label'].strip()) and type(x.get('amount_krw')) is int and 0<x['amount_krw']<=10**15 and type(x.get('term_months')) is int and 1<=x['term_months']<=600 for x in value)
    if req.field=='calculation_kind':return value in ('deposit','savings','예금','적금','일시납','월납입')
    return isinstance(value,str) and bool(value.strip()) and len(value)<=500

def parse_single(req,text):
    s=text.strip().rstrip('?!。').strip()
    if s in ('모름','모르겠어요','미정','모르겠습니다','모르겠어','건너뛰기'):return {'value':None,'quote':text,'source':'user_declined'}
    if req.kind=='money':
        if s in ('없어요','없습니다','없어','0원','0'):v=0
        else:
            m=re.fullmatch(rf'(?P<v>{MONEY})\s*(?:정도|씩|이에요|입니다|이요|요)?',s);v=money(m['v']) if m else None
    elif req.kind=='months':
        m=re.fullmatch(rf'(?P<v>{DURATION})\s*(?:동안|이에요|입니다|이요|요)?',s);v=months(m['v']) if m else None
    elif req.kind=='rate':
        m=re.fullmatch(r'(?:연\s*)?(\d+(?:\.\d+)?)\s*%',s);v=float(m[1]) if m else None
    elif req.kind=='goals':v=goals_from(s)
    elif req.kind=='text' and len(s)<=100 and not re.search(r'추천|비교|어떻게|\?',s):v=s
    else:v=None
    return fact(v,text) if v is not None and check_value(req,v) else None
