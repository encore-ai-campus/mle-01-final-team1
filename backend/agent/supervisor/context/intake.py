"""Conservative explicit input extraction for standalone preview. No inferred rates."""
import re

from agent.consultation.amounts import additional_savings, personal_funding_text, DEPOSIT_TOTAL, OWN_FUNDS, SAVING_TERM, DURATION, MONEY, parse_money as money, parse_months as months

def fact(value, quote, source='user_reported'):
    return {'value':value,'quote':quote,'source':source}

def one(text, patterns, parser, *, role_quote=False):
    if isinstance(patterns,str):patterns=[patterns]
    matches=[]
    for p in patterns:
        for m in re.finditer(p,text,re.I):
            v=parser(m['v'])
            if v is None:continue
            quote=m['v']
            # "1년 동안 납입" vs "앞으로 1년 뒤": a bare period that recurs cannot prove
            # which role it plays, so keep the matched phrase that names the role.
            if role_quote and text.count(quote)>1 and text.count(m[0].strip())==1:quote=m[0].strip()
            matches.append((v,quote))
    if matches and all(x[0]==matches[0][0] for x in matches):return fact(*matches[0])
    return None

# Periods whose meaning depends on the surrounding words (elapsed, total term, horizon).
ROLE_PERIODS=frozenset({'contract_elapsed_months','contract_term_months','horizon_months'})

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
 'term_months': ([SAVING_TERM,rf'(?:예치\s*기간|저축\s*기간|희망\s*기간)\s*(?:은|는|이|가|:)?\s*(?P<v>{DURATION})'],months),
 'deposit_total_krw': (DEPOSIT_TOTAL,money),
 'emergency_reserve_krw': ([rf'비상금(?:으로|은|을)?\s*(?P<v>{MONEY})',rf'(?P<v>{MONEY})\s*(?:정도)?(?:는|은|을)?\s*(?:언제든|언제라도|필요할\s*때)\s*(?:꺼낼|찾을|인출|사용)'],money),
 'deposit_principal_krw': (rf'(?:나머지|예치할\s*돈|예금할\s*돈)\s*(?P<v>{MONEY})',money),
 'initial_savings_krw': (rf'(?:현재|지금)?\s*(?:모아둔|모은|초기|기존\s*저축)\s*(?:돈|자금|금액|액)?\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'jeonse_deposit_krw': (rf'전세\s*보증금(?:이|은|을)?\s*(?P<v>{MONEY})',money),
 'own_funds_krw': ([OWN_FUNDS, rf'모아둔\s*돈\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})'],money),
 'loan_amount_krw': (rf'(?:필요한\s*대출액|대출\s*필요액)\s*(?:은|는|이|가)?\s*(?P<v>{MONEY})',money),
 'monthly_budget_krw': (rf'(?:매달|매월|월)\s*(?:최대\s*)?(?P<v>{MONEY})\s*(?:까지|씩|정도|을|를)?\s*(?:저축|모으|적립|저금|가능|여유)',money),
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
    funds = personal_funding_text(text)
    for field,(patterns,parser) in PATTERNS.items():
        source = funds if field in ('deposit_total_krw','own_funds_krw') else text
        value=one(source,patterns,parser,role_quote=field in ROLE_PERIODS)
        if value is not None:out[field]=value
    if template_id not in ('contract_switch','deposit_switch','maintain_and_add','policy_switch','contract_maturity'):
        out={k:v for k,v in out.items() if not k.startswith('contract_') and k not in ('additional_monthly_krw','new_term_months')}
    else:
        additional, _ = additional_savings(funds)
        out.update({key:fact(*pair) for key,pair in additional.items()})
        # Never reuse existing contributions/contract term as the new savings inputs.
        out.pop('monthly_contribution_krw',None);out.pop('term_months',None)
        # Isolate the existing contract sentence from an additional budget.
        existing=re.split(r'(?:추가로|별도로|신규\s*적금|새로운\s*상품)',text,maxsplit=1)[0]
        c=one(existing,*PATTERNS['contract_monthly_krw'])
        if c is not None:out['contract_monthly_krw']=c
        if template_id=='deposit_switch':out.pop('contract_monthly_krw',None)
    if re.search(r'(?:모아둔|모은|기존\s*저축)\s*(?:돈|자금|액)?\s*(?:은|는|이|가)?\s*(?:따로\s*)?(?:없어요|없습니다|없어|없고|없다)',text):out['initial_savings_krw']=fact(0,'기존 저축 없음')
    if template_id in ('simple_calculation','product_based_calculation'):
        # Both templates require the stated contribution and period.
        amount=one(text,[rf'(?:원금|예치금|납입액|매달|매월|월)\s*(?:은|는|이|가|:)?\s*(?P<v>{MONEY})',rf'(?P<v>{MONEY})\s*(?:을|를|씩)?\s*(?=\d+\s*(?:개월|년|달)|예치|저축|납입)'],money)
        term=one(text,[rf'(?P<v>{DURATION})\s*(?:간|동안)?\s*(?=(?:더\s*)?(?:예치|저축|납입|만기|짜리|넣|붓|부으|부어|모으|모아))',rf'(?:기간|만기)\s*(?:은|는|이|가|:)?\s*(?P<v>{DURATION})'],months)
        if amount:out['calculation_amount_krw']=amount
        if term:out['term_months']=term
    if template_id=='simple_calculation':
        # A product calculation uses the product's disclosed rate, never a stated one.
        rate=one(text,r'(?:연\s*|금리\s*(?:은|는|이|가|:)?\s*)(?P<v>\d+(?:\.\d+)?)\s*%',float)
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
    from agent.supervisor.planning.tasks.calculation_catalog import parse_calculation
    parsed=parse_calculation(text)
    if parsed and parsed[0]==template_id:out.update(parsed[1])
    from agent.supervisor.planning.tasks.lookup_catalog import parse_lookup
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
    from agent.supervisor.planning.scoped_execution import SUPPORTED, extract_scoped
    if template_id in SUPPORTED:
        return extract_scoped(template_id, text)
    return out

def check_value(req,value):
    if req.field.startswith('scoped_'):
        from agent.supervisor.planning.scoped_execution import SUPPORTED, registered_fields, normalize
        for tid in SUPPORTED:
            f = dict(registered_fields(tid)).get(req.field)
            if f is not None:
                try:
                    normalize(f, value)
                    return True
                except ValueError:
                    return False
        return False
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
