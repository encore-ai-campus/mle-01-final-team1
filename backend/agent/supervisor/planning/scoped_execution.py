"""Declarative, server-owned scalar input scopes and deterministic Fund jobs.

Every field is registered with Profile. A job maps verified consultation facts
into a single specialist scope; it never contains a model-authored tool call.
The parent graph still owns dispatch, revisions and result acceptance.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from agent.supervisor.planning.tasks.coverage import MODES


@dataclass(frozen=True)
class InputField:
    key: str
    label: str
    kind: str = 'money'
    choices: tuple[str, ...] = ()
    required: bool = True


@dataclass(frozen=True)
class Job:
    branch: str | None
    leaf: str
    tool: str
    fields: tuple[tuple[str, str], ...]
    constants: tuple[tuple[str, object], ...] = ()
    title: str = ''


F = InputField
METHODS = ('simple', 'annual_compound', 'semiannual_compound', 'quarterly_compound', 'monthly_compound')
TIMINGS = ('beginning', 'end')
ACTIONS = ('keep', 'terminate')
REPAY = ('equal_payment', 'equal_principal', 'bullet')
RATE_TYPES = ('fixed', 'variable_assumed')
STRATEGIES = frozenset({'savings_plan_comparison', 'housing_cost_comparison', 'multi_contract_reallocation',
                        'goal_debt_allocation', 'goal_funding_comparison'})
LEAVES = frozenset(MODES)
SUPPORTED = STRATEGIES | LEAVES
PREFIXES = {'savings_plan_comparison':'savecmp', 'housing_cost_comparison':'housingcmp',
            'multi_contract_reallocation':'contracts', 'goal_debt_allocation':'goaldebt',
            'goal_funding_comparison':'goalfund', 'existing_contract_projection':'contractcalc',
            'loan_prepayment_calculation':'prepay', 'loan_capacity_calculation':'capacity', 'asset_projection':'assets'}


def source_key(tid, key):
    return 'scoped_' + PREFIXES[tid] + '_' + key


# All fields, including conditional variants, are registered for Profile and UI.
# Optional does not mean default zero; a missing amount is never fabricated.
SAVINGS = tuple(F(f'{p}_{k}', f'{label} {desc}', kind, choices, required)
    for p, label in (('a','저축안 A'),('b','저축안 B'))
    for k,desc,kind,choices,required in (
        ('monthly_contribution_krw','월 납입액','money',(),True),
        ('term_months','납입 기간','months',(),True),
        ('annual_rate_pct','명목 연금리','rate',(),False))) + (
    F('interest_method','공통 이자 방식(단리/연복리/반기복리/분기복리/월복리)','text',METHODS,False),
    F('contribution_timing','공통 납입 시점(월초/월말)','text',TIMINGS,False),
    F('tax_rate_pct','공통 세율(%)','rate',(),False),
)
HOUSING = (
    F('horizon_months','주거비 비교 기간','months'),
    F('available_cash_krw','두 대안에 공통으로 사용할 가용 현금'),
    F('rent_deposit_krw','월세 보증금'), F('monthly_rent_krw','월세 월 납부액'),
    F('rent_fees_krw','월세안의 비환급 기타 총비용(없으면 0원)'),
    F('jeonse_deposit_krw','전세 보증금'),
    F('jeonse_fees_krw','전세안의 비환급 기타 총비용(없으면 0원)'),
    F('loan_annual_rate_pct','전세 부족액의 가정 연금리(부족액이 있을 때)','rate',(),False),
)
CONTRACTS = (F('horizon_months','계약 운용안 공통 비교 기간','months'),
             F('available_cash_krw','계약 밖 공통 가용 현금'),
             F('monthly_free_budget_krw','두 계약에 배정하기 전 공통 월 가용예산')) + tuple(
    F(f'{p}_{k}', f'계약 {label} {desc}')
    for p,label in (('a','A'),('b','B')) for k,desc in (
        ('keep_value_krw','비교 종료일 확인된 순수령액'),
        ('net_refund_krw','지금 해지하면 받는 비용 차감 후 순환급금'),
        ('monthly_due_krw','유지에 필요한 월 납입액'))) + tuple(
    F(f'{p}_{c}_action',f'운용안 {label}의 계약 {cl} 처리(유지/해지)','text',ACTIONS)
    for p,label in (('a','A'),('b','B')) for c,cl in (('a','A'),('b','B')))
GOAL = (F('target_amount_krw','목표 금액'), F('initial_goal_assets_krw','목표에만 쓸 초기자금'),
        F('monthly_free_budget_krw','생활비 및 기존 의무상환 이후 월 여유예산'),
        F('horizon_months','공통 목표 기간','months'))
DEBT = GOAL + (F('loan_balance_krw','기존 대출 잔여원금'), F('loan_annual_rate_pct','기존 대출 확정 고정 연금리','rate'),
               F('loan_term_months','기존 대출 남은 기간','months'),
               F('loan_repayment_method','기존 상환 방식(원리금균등/원금균등/만기일시)','text',REPAY),
               F('extra_repayment_fee_krw','매회 추가상환 수수료(월별 고정액, 없으면 0원)'),
               F('extra_repayment_permission','매월 추가상환 허용 및 수수료 조건 확인(허용)','text',('allowed',)),
               F('balanced_savings_share_pct','중간 대안의 저축 배분 비율(%)','rate',(),False))
FUNDING = GOAL + (F('loan_annual_rate_pct','부족분 대출 가정 연금리','rate',(),False),
                  F('loan_term_months','가정 대출 상환기간','months',(),False),
                  F('loan_repayment_method','가정 상환 방식(원리금균등/원금균등/만기일시)','text',REPAY,False),
                  F('loan_fees_krw','가정 대출 별도 총수수료(없으면 0원)',required=False),
                  F('post_goal_monthly_budget_krw','목표 지출 후 월 상환 가능 예산',required=False))
# Existing four leaf IDs use the same native Fund schemas, but unique input names
# avoid short-profile aliases (e.g. total_assets_krw) becoming DB reads.
FIELDS = {'savings_plan_comparison':SAVINGS, 'housing_cost_comparison':HOUSING,
          'multi_contract_reallocation':CONTRACTS, 'goal_debt_allocation':DEBT,
          'goal_funding_comparison':FUNDING}
for tid, (_, fields, _) in MODES.items():
    FIELDS[tid] = tuple(F(f.key, f.label, f.kind, f.choices) for f in fields)
# Additional exact maturity modes of existing contracts (no invented rates).
MATURITY_FIELDS = (F('maturity_kind','계약 유형(예금/적금)','text',('deposit','savings')),
    F('maturity_principal_krw','예금 원금',required=False),
    F('maturity_monthly_contribution_krw','적금 월 납입액',required=False),
    F('maturity_term_months','계약 전체 만기 기간','months'),
    F('maturity_annual_rate_pct','기존 확정 약정 연금리','rate'),
    F('maturity_interest_method','기존 약정 이자 방식(단리/연복리/반기복리/분기복리/월복리)','text',METHODS),
    F('maturity_contribution_timing','적금 납입 시점(월초/월말)','text',TIMINGS,False),
    F('maturity_tax_rate_pct','기존 계약 세율(%)','rate',(),False))
FIELDS['existing_contract_projection'] += MATURITY_FIELDS
FIELDS['asset_projection'] += (F('additional_monthly_expense_krw','별도 추가 월 지출',required=False),)

# All text choices have deterministic normalization. They never come from an
# LLM-created enumeration that lacks the user's actual source value.
ENUM = {
    '단리':'simple','연복리':'annual_compound','반기복리':'semiannual_compound','분기복리':'quarterly_compound','월복리':'monthly_compound',
    '월초':'beginning','월말':'end','유지':'keep','해지':'terminate','허용':'allowed','예금':'deposit','적금':'savings',
    '원리금균등':'equal_payment','원리금균등상환':'equal_payment','원금균등':'equal_principal','원금균등상환':'equal_principal',
    '만기일시':'bullet','만기일시상환':'bullet','고정금리':'fixed','고정':'fixed','변동금리가정':'variable_assumed',
    '변동가정':'variable_assumed','세전':'gross','세후':'net','동의':'true','예':'true','네':'true','True':'true',
}


def mode(tid, question):
    if tid == 'existing_contract_projection' and '해지' not in question:
        return 'maturity_savings' if '적금' in question and '예금' not in question else 'maturity_deposit' if '예금' in question and '적금' not in question else 'maturity'
    if tid == 'savings_plan_comparison':
        # Explicit interest questions must not silently take the principal-only path.
        return 'interest' if re.search(r'금리|이율|이자|복리|단리|수익|세후|세전|만기\s*(?:금액|수령액|수령금)|연\s*\d+(?:\.\d+)?\s*%', question) and not re.search(r'이자\s*(?:제외|없이|빼고)|원금만|무이자',question) else 'principal'
    return 'default'


def registered_fields(tid):
    return tuple((source_key(tid,f.key), f) for f in FIELDS[tid])


def requested_fields(tid, question):
    md = mode(tid,question)
    fields = FIELDS[tid]
    if tid == 'existing_contract_projection':
        if md == 'default': fields=tuple(f for f in fields if not f.key.startswith('maturity_'))
        else:
            fields=MATURITY_FIELDS
            if md in {'maturity_savings','maturity_deposit'}:
                selected={'maturity_savings':'maturity_monthly_contribution_krw','maturity_deposit':'maturity_principal_krw'}[md]
                fields=tuple(F(f.key,f.label,f.kind,f.choices,True if f.key in {selected,'maturity_contribution_timing'} and (f.key!='maturity_contribution_timing' or md=='maturity_savings') else f.required)
                    for f in fields if f.key not in {'maturity_kind', 'maturity_principal_krw' if md=='maturity_savings' else 'maturity_monthly_contribution_krw'} and (md=='maturity_savings' or f.key!='maturity_contribution_timing'))
    if tid == 'existing_contract_projection' and md != 'default' and '세후' in question:
        fields=tuple(F(f.key,f.label,f.kind,f.choices,True if f.key=='maturity_tax_rate_pct' else f.required) for f in fields)
    if tid == 'savings_plan_comparison' and md == 'interest':
        fields=tuple(F(f.key,f.label,f.kind,f.choices, f.key!='tax_rate_pct' or '세후' in question) for f in fields)
    if tid == 'savings_plan_comparison' and md == 'principal':
        fields=tuple(f for f in fields if f.required)
    if tid == 'goal_debt_allocation' and explicit_middle_share(question) is not None:
        fields=tuple(F(f.key,f.label,f.kind,f.choices,True if f.key=='balanced_savings_share_pct' else f.required) for f in fields)
    if tid == 'goal_debt_allocation' and explicit_middle_share(question) is None:
        fields=tuple(f for f in fields if f.key!='balanced_savings_share_pct')
    if tid == 'asset_projection':
        extra = bool(re.search(r'별도\s*추가\s*월\s*지출|추가\s*월\s*지출|월\s*추가\s*지출', question))
        fields=tuple(F(f.key,f.label,f.kind,f.choices,True if extra and f.key=='additional_monthly_expense_krw' else f.required) for f in fields if extra or f.key!='additional_monthly_expense_krw')
    return tuple((source_key(tid,f.key),f) for f in fields)


def normalize(field, value):
    if field.choices:
        if type(value) is bool and field.choices==('true',): value='true' if value else 'false'
        if isinstance(value,str): value=ENUM.get(re.sub(r'\s+','',value),value.strip())
        if value not in field.choices: raise ValueError('SCOPED_INVALID_CHOICE:'+field.key)
        return True if field.choices==('true',) else value
    if field.kind=='money' and type(value) is int and 0<=value<=10**15: return value
    if field.kind=='months' and type(value) is int and 1<=value<=600: return value
    if field.key == 'balanced_savings_share_pct':
        if type(value) in (int, float) and 0 < value < 100 and int(value) == value:
            return int(value)
        raise ValueError('SCOPED_INVALID_ALLOCATION_SHARE')
    if field.kind=='rate' and type(value) in (int,float) and 0<=value<=100: return value
    if field.kind=='text' and isinstance(value,str) and 0<len(value.strip())<=500: return value.strip()
    raise ValueError('SCOPED_INVALID_VALUE:'+field.key)


def explicit_middle_share(question):
    """One explicitly requested middle sample, not an inferred optimal allocation."""
    if not re.search(r'중간\s*(?:안|대안|배분|비중)|병행\s*(?:안|대안)', question) or '비교' not in question:
        return None
    if re.search(r'말고|제외|않|아니라|정정|취소|\d+\s*대\s*\d+|중간\s*(?:안|대안)만|두\s*가지|%\s*만', question):
        return None
    rows = list(re.finditer(r'저축\s*(?:비중\s*)?(?P<v>[1-9]\d?)\s*%', question))
    if len(rows) != 1:
        return None
    other = list(re.finditer(r'(?:추가\s*)?상환\s*(?:비중\s*)?(?P<v>\d{1,3})\s*%', question))
    value = int(rows[0]['v'])
    if other and (len(other) != 1 or int(other[0]['v']) != 100-value):
        return None
    return value, rows[0][0]


_PLAN_LABEL = re.compile(r'(?:저축\s*안|저축\s*계획|플랜|방안|대안)\s*(?P<p>[A-Za-z])(?![A-Za-z])')
_SENTENCE_END = re.compile(r'[.!?。\n](?!\d)')


def _two_plans(text):
    """The two plan descriptions, or None when their boundary is not explicit."""
    parts = re.split(r'\s*(?:\bvs\.?\b|대비|와\s+비교할)\s*', text, flags=re.I)
    if len(parts) == 2:
        return parts
    labels = list(_PLAN_LABEL.finditer(text))
    if [m['p'].upper() for m in labels] != ['A', 'B']:
        return None
    first, second = labels
    # A later sentence states common conditions, not plan B alone.
    tail = _SENTENCE_END.split(text[second.start():], maxsplit=1)[0]
    return [text[first.start():second.start()], tail]


def extract_scoped(tid, text):
    """Recognize explicit labelled values, plus a narrow ordinary two-plan syntax.

    The exact value substring is retained. Profile may ask for anything else.
    No number is copied from another plan or user profile.
    """
    if tid not in SUPPORTED or not isinstance(text,str) or len(text)>16000:
        return {}
    if re.search(r'아니라|아닌데|정정|취소|이상|이하|미만|초과|정도|대략|[~～]',text):
        return {}
    from agent.consultation.amounts import MONEY,DURATION,parse_money,parse_months
    out={}
    def add(key, val, quote):
        f=next((f for f in FIELDS[tid] if f.key==key),None)
        if f is None: return
        try: val=normalize(f,val)
        except ValueError:return
        # Profile validates textual enums using the registry's text kind.
        if f.choices==('true',): val='true'
        full=source_key(tid,key)
        if full in out and (out[full] is None or out[full]['value']!=val): out[full]=None
        elif full not in out: out[full]={'value':val,'quote':quote,'source':'user_reported'}
    for full,f in registered_fields(tid):
        # The UI label (without parenthetical helper) and machine key are
        # aliases of the same registered field, not independent interpretations.
        label=f.label.split('(')[0].strip()
        aliases = (full,label)
        if tid == 'asset_projection' and f.key == 'additional_monthly_expense_krw':
            aliases += ('추가 월 지출','월 추가 지출')
        names='|'.join(re.escape(n) for n in aliases)
        if f.kind=='money': pat=MONEY; parse=parse_money
        elif f.kind=='months':pat=DURATION;parse=parse_months
        elif f.kind=='rate':pat=r'\d+(?:\.\d+)?\s*%';parse=lambda q:float(q.replace('%','').strip())
        else:
            choices=set(f.choices)|{a for a,b in ENUM.items() if b in f.choices}
            if not choices:continue
            pat='|'.join(re.escape(a) for a in sorted(choices,key=len,reverse=True));parse=lambda q:q
        for m in re.finditer(rf'(?<![\w])(?:{names})\s*(?::|=|은|는|이|가)?\s*(?P<v>{pat})(?![\d.])',text,re.I):
            try:val=parse(m['v'])
            except (ValueError,TypeError):continue
            if val is not None:add(f.key,val,m.group(0))
    if tid == 'goal_debt_allocation':
        share = explicit_middle_share(text)
        if share is not None:
            add('balanced_savings_share_pct', share[0], share[1])
    if tid=='savings_plan_comparison':
        # Only two explicitly separated or labelled plans. Repeated identical
        # values remain separately scoped; no broad "find all numbers" rule.
        parts=_two_plans(text)
        if parts:
            for p,part in zip(('a','b'),parts):
                a=list(re.finditer(rf'(?:매월|매달|월)\s*(?P<v>{MONEY})',part))
                t=list(re.finditer(rf'(?P<v>{DURATION})\s*(?:동안|저축|적금|만기|모으|납입|,|$)',part))
                r=list(re.finditer(r'(?:연\s*|금리\s*)(?P<v>\d+(?:\.\d+)?\s*%)',part))
                if len(a)==1:add(p+'_monthly_contribution_krw',parse_money(a[0]['v']),part.strip())
                if len(t)==1:add(p+'_term_months',parse_months(t[0]['v']),part.strip())
                if len(r)==1:add(p+'_annual_rate_pct',float(r[0]['v'].replace('%','').strip()),part.strip())
    return {k:v for k,v in out.items() if v is not None}


def field_values(tid, question, facts):
    values={}; missing=[]
    for key,f in requested_fields(tid,question):
        row=facts.get(key) or {}
        if row.get('value') is None:
            if f.required:missing.append(key)
            continue
        values[f.key]=normalize(f,row['value'])
    return values,missing


def _job(tid, branch, leaf, tool, keys, *, constants=(), title='', mapping=None):
    pairs=tuple((arg,source_key(tid,field)) for arg,field in (mapping if mapping is not None else ((k,k) for k in keys)))
    return Job(branch,leaf,tool,pairs,tuple(constants),title)


def _interest_job(tid, branch, leaf, values, *, stem='', contract=False, deposit=False):
    p=stem
    rate='annual_rate_pct';term='term_months';monthly='monthly_contribution_krw'
    interest=values['maturity_interest_method' if contract else 'interest_method']
    cp={'annual_compound':1,'semiannual_compound':2,'quarterly_compound':4,'monthly_compound':12}
    mapping=[('annual_rate_pct',p+rate),('term_months',p+term)]
    if deposit: mapping.append(('principal_krw',p+'principal_krw'))
    else: mapping.append(('monthly_contribution_krw',p+monthly));mapping.append(('contribution_timing','maturity_contribution_timing' if contract else 'contribution_timing'))
    tax='maturity_tax_rate_pct' if contract else 'tax_rate_pct'
    if tax in values:mapping.append(('tax_rate_pct',tax))
    constants=[('interest_type','simple' if interest=='simple' else 'compound'),('compounds_per_year',cp.get(interest))]
    if tax not in values:constants.append(('tax_rate_pct',None))
    return _job(tid,branch,leaf,'calculate_deposit_maturity' if deposit else 'calculate_savings_maturity',(),mapping=mapping,constants=constants,
                title='명시한 약정 또는 가정의 만기 금액 계산; 실제 지급액 보장 아님')


def compile_jobs(tid, question, facts):
    """Only typed fixed jobs. Missing conditional input is returned, never guessed."""
    if tid == 'housing_cost_comparison' and re.search(r'변동금리|원리금균등|원금균등|월세.*대출|기회비용', question):
        raise ValueError('SCOPED_HOUSING_ASSUMPTION_UNSUPPORTED')
    if tid == 'goal_debt_allocation':
        share = explicit_middle_share(question)
        key = source_key(tid, 'balanced_savings_share_pct')
        explicit = (facts.get(key) or {}).get('value')
        has_ratio = bool(re.search(r'(?:저축|상환|배분|비중)\s*(?:비중\s*)?\d+(?:\.\d+)?\s*%|\d+\s*대\s*\d+', question))
        if (has_ratio or explicit is not None) and (share is None or (explicit is not None and explicit != share[0])):
            raise ValueError('SCOPED_CUSTOM_ALLOCATION_UNSUPPORTED')
    if tid == 'savings_plan_comparison' and (len(re.findall(r'\bvs\.?\b',question,re.I))>1 or re.search(r'저축안\s*C|세\s*가지\s*저축',question)):
        raise ValueError('SCOPED_THIRD_PLAN_UNSUPPORTED')
    values,missing=field_values(tid,question,facts)
    if missing: return (),values,missing
    md=mode(tid,question)
    if tid=='savings_plan_comparison':
        jobs=[]
        use_interest=md=='interest'
        for p,sid in (('a','plan_a'),('b','plan_b')):
            if use_interest:jobs.append(_interest_job(tid,sid,'simple_calculation',values,stem=p+'_'))
            else:jobs.append(_job(tid,sid,'savings_principal','calculate_savings_principal',(),mapping=(('monthly_contribution_krw',p+'_monthly_contribution_krw'),('term_months',p+'_term_months')),title='이자 미반영 납입원금 계산'))
        return tuple(jobs),values,[]
    if tid=='housing_cost_comparison':
        # Same baseline cash, same horizon, separate scenario scopes. Loan is
        # a hypothetical fixed interest-only bridge, not an approved product.
        common=('horizon_months','available_cash_krw')
        gap_exists = values['jeonse_deposit_krw'] > max(0, values['available_cash_krw'] - values['jeonse_fees_krw'])
        if gap_exists and 'loan_annual_rate_pct' not in values:
            return (), values, [source_key(tid, 'loan_annual_rate_pct')]
        rate_mapping = (('loan_annual_rate_pct','loan_annual_rate_pct'),) if gap_exists else ()
        rate_constants = () if gap_exists else (('loan_annual_rate_pct',0),)
        return (_job(tid,'rent','asset_projection','calculate_scoped_housing_cost',(),mapping=tuple((k,k) for k in common)+(('deposit_krw','rent_deposit_krw'),('monthly_rent_krw','monthly_rent_krw'),('fees_krw','rent_fees_krw')),constants=(('housing_kind','rent'),('loan_annual_rate_pct',0)),title='월세안 비용과 잠긴 보증금'),
                _job(tid,'jeonse','housing_gap_calculation','calculate_scoped_housing_cost',(),mapping=tuple((k,k) for k in common)+(('deposit_krw','jeonse_deposit_krw'),('fees_krw','jeonse_fees_krw'))+rate_mapping,constants=(('housing_kind','jeonse'),('monthly_rent_krw',0))+rate_constants,title='전세안 자기자금·부족액·가정 이자 및 비용')),values,[]
    if tid=='multi_contract_reallocation':
        common=tuple(f.key for f in CONTRACTS if not f.key.endswith('_action'))
        return tuple(_job(tid,sid,'existing_contract_projection','calculate_scoped_reallocation',(),mapping=tuple((k,k) for k in common)+(('a_action',p+'_a_action'),('b_action',p+'_b_action')),title='독립 계약 운용안의 현금·예산·순수령액') for p,sid in (('a','allocation_a'),('b','allocation_b'))),values,[]
    if tid=='goal_debt_allocation':
        keys=tuple(f.key for f in DEBT if f.key!='balanced_savings_share_pct')
        share = values.get('balanced_savings_share_pct', 50)
        if type(share) not in (int,float) or not 0 < share < 100 or int(share)!=share:
            raise ValueError('SCOPED_CUSTOM_ALLOCATION_INVALID')
        jobs=[]
        for sid,pct in (('saving_first',100),('balanced',int(share)),('repay_first',0)):
            if sid=='balanced' and 'balanced_savings_share_pct' in values:
                mapping=tuple((k,k) for k in keys)+(('savings_share_pct','balanced_savings_share_pct'),)
                jobs.append(_job(tid,sid,'financial_goal','calculate_scoped_goal_debt',(),mapping=mapping,title='명시한 저축·추가상환 배분(이자·비용 포함)'))
            else:
                jobs.append(_job(tid,sid,'financial_goal','calculate_scoped_goal_debt',keys,constants=(('savings_share_pct',pct),),title='순저축 목표와 기존 부채 추가상환 배분(이자·비용 포함)'))
        return tuple(jobs),values,[]
    if tid=='goal_funding_comparison':
        keys=tuple(f.key for f in GOAL)
        gap_exists = values['target_amount_krw'] > values['initial_goal_assets_krw'] + values['monthly_free_budget_krw']*values['horizon_months']
        if gap_exists:
            required = tuple(f.key for f in FUNDING if f.key not in keys)
            missing = [source_key(tid,k) for k in required if k not in values]
            if missing:
                return (),values,missing
            keys += required
        return (_job(tid,'self_funded','financial_goal','calculate_goal_amount',(),mapping=(('target_amount_krw','target_amount_krw'),('initial_goal_assets_krw','initial_goal_assets_krw'),('months','horizon_months'),('monthly_contribution_krw','monthly_free_budget_krw')),constants=(('usable_support_krw',0),),title='지출 목표를 위한 자기자금 및 부족액(이자 미반영)'),
                _job(tid,'loan_gap','loan_capacity_calculation','calculate_scoped_goal_funding',keys,title='같은 자기자금의 양의 부족액만 가정 대출로 조달·상환 부담 평가')),values,[]
    if tid=='existing_contract_projection' and md!='default':
        kind=values.get('maturity_kind') or ('savings' if md=='maturity_savings' else 'deposit' if md=='maturity_deposit' else None)
        if kind not in ('savings','deposit'):
            return (),values,[source_key(tid,'maturity_kind')]
        needed=['maturity_principal_krw'] if kind=='deposit' else ['maturity_monthly_contribution_krw','maturity_contribution_timing']
        absent=[source_key(tid,k) for k in needed if k not in values]
        if absent:return (),values,absent
        return (_interest_job(tid,None,tid,values,stem='maturity_',contract=True,deposit=kind=='deposit'),),values,[]
    # Single-scope legacy tool uses the actual existing Fund input schema.
    tool,fs,_=MODES[tid]
    old_facts={f.key:{'value':values[f.key]} for f in fs}
    from agent.supervisor.planning.tasks.coverage import validated_inputs,mode_supported
    if not mode_supported(tid,question): raise ValueError('SCOPED_MODE_UNSUPPORTED')
    validated_inputs(tid,old_facts)
    constants=()
    if tid=='asset_projection':
        constants=(('assume_other_assets_constant',True),('existing_debt_schedule',[]),('deposits',[]),('savings',[]),('loans',[]),('benefits',[]),('events',[]),('eligible_expense_monthly_krw',None),('include_assumed_benefits',False))
        if 'additional_monthly_expense_krw' not in values:
            constants += (('additional_monthly_expense_krw',0),)
    elif tid=='loan_prepayment_calculation': constants=(('fees_krw',None),)
    keys=tuple(f.key for f in fs if f.key not in dict(constants))
    if tid=='asset_projection' and 'additional_monthly_expense_krw' in values:
        keys += ('additional_monthly_expense_krw',)
    return (_job(tid,None,tid,tool,keys,constants=constants,title=MODES[tid][2]),),values,[]
