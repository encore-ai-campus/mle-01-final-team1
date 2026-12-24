"""No-search command templates. These describe calculation intent, never compute money.

Every production promotion requires a full standalone grammar match. Broader
natural language remains eligible for the existing bounded planner. All numeric
arguments originate in a user quote or a server-validated clarification answer.
"""
from dataclasses import dataclass
import re

@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = 'money'

@dataclass(frozen=True)
class Calculation:
    title: str
    fields: tuple[Field, ...]
    tool: str
    example: str
    bindings: tuple[tuple[str,str], ...]
    assumptions: str = ''

F=Field
AM=F('calculation_amount_krw','월 납입액 또는 일시 예치금')
TERM=F('term_months','계산 기간','months')
RATE=F('calculation_rate_pct','적용할 연이율(%)','rate')
KIND=F('calculation_kind','적금 또는 예금','text')
ASSUME='명목 연이율 가정, 단리, 세전 기준; 적금은 월말 정액 납입. 실제 상품 가입·약정 또는 세후 수령액을 보장하지 않음.'
CALCULATIONS={
 'simple_calculation':Calculation('입력 조건으로 적금·예금 이자 계산',(AM,TERM,RATE,KIND),'calculate_savings_maturity / calculate_deposit_maturity','5만원씩 3%에 1년 적금하면 얼마야?',(('monthly_contribution_krw 또는 principal_krw',AM.key),('term_months',TERM.key),('annual_rate_pct',RATE.key)),ASSUME),
 'savings_principal':Calculation('적금 원금 계산',(F('monthly_contribution_krw','월 납입액'),TERM),'calculate_savings_principal','매달 5만원씩 1년 모으면 원금은 얼마야?',(('monthly_contribution_krw','monthly_contribution_krw'),('term_months','term_months')),'이자 제외; 동일 월 납입 가정.'),
 'deposit_allocation_calculation':Calculation('보유금과 비상금 분리 계산',(F('deposit_total_krw','운용할 전체 보유자금'),F('emergency_reserve_krw','남길 비상금')),'calculate_deposit_allocation','보유자금 1000만원에서 비상금 300만원 빼면 예치금 얼마야?',(('deposit_total_krw','deposit_total_krw'),('emergency_reserve_krw','emergency_reserve_krw')),'비상금은 예치하지 않음.'),
 'loan_payment_calculation':Calculation('가정 대출의 상환액 계산',(F('loan_principal_krw','대출 원금'),TERM,RATE,F('repayment_method','상환 방식','text')),'calculate_loan_schedule','대출 1000만원 연 5% 3년 원리금균등 상환하면 월 상환액 얼마야?',(('principal_krw','loan_principal_krw'),('annual_rate_pct',RATE.key),('term_months',TERM.key),('repayment_method','repayment_method')),'고정 명목 연이율, 월말 상환 가정; 승인·실제 금리·수수료 보장 없음.'),
 'cashflow_calculation':Calculation('월 현금흐름 계산',(F('monthly_net_income_krw','월 실수령액'),F('monthly_living_expenses_krw','월 생활비'),F('monthly_debt_payment_krw','월 부채 상환액')),'calculate_cashflow','월 실수령액 300만원 생활비 150만원 월 대출상환액 30만원이면 월 여유자금 얼마야?',(('monthly_net_income_krw','monthly_net_income_krw'),('monthly_living_expenses_krw','monthly_living_expenses_krw'),('monthly_debt_payment_krw','monthly_debt_payment_krw')),'명시한 월 수입·지출만 반영; 미입력 추가 지출·저축·지원금은 반영하지 않음.'),
 'net_worth_calculation':Calculation('순자산 계산',(F('total_assets_krw','총자산'),F('total_debt_krw','총부채')),'calculate_net_worth','총자산 3000만원 총부채 1000만원이면 순자산 얼마야?',(('total_assets_krw','total_assets_krw'),('total_debt_krw','total_debt_krw')),'제공된 자산과 부채의 차이; 시가·누락 부채 검증 아님.'),
 'debt_burden_calculation':Calculation('월 부채 상환 부담률 계산',(F('monthly_net_income_krw','월 실수령액'),F('monthly_debt_payment_krw','월 부채 상환액')),'calculate_debt_burden','월 실수령액 300만원 월 대출상환액 60만원이면 부채 부담률 얼마야?',(('monthly_net_income_krw','monthly_net_income_krw'),('monthly_debt_payment_krw','monthly_debt_payment_krw')),'월 실수령액 대비 상환액 비율; 규제상 DSR 또는 대출 자격 판단 아님.'),
 'housing_gap_calculation':Calculation('전세보증금 부족액 산술 계산',(F('jeonse_deposit_krw','전세보증금'),F('own_funds_krw','투입할 자기자금')),'calculate_housing_funding_gap','전세보증금 1억원 자기자금 4000만원이면 부족액 얼마야?',(('jeonse_deposit_krw','jeonse_deposit_krw'),('own_funds_krw','own_funds_krw')),'필요 자금과 대출 승인 가능액은 별개; 대출 검색 없음.'),
 'goal_gap_calculation':Calculation('목표자금 부족액 계산',(F('target_amount_krw','목표 금액'),F('available_assets_krw','현재 목표에 사용할 자금')),'calculate_funding_gap','목표금액 2000만원 현재자금 500만원이면 부족액 얼마야?',(('target_amount_krw','target_amount_krw'),('available_assets_krw','available_assets_krw')),'사용자 지정 자금만 반영; 추가 비용·지원금 미반영.'),
 'fixed_rate_comparison':Calculation('지정 금리 두 가지의 만기금 비교',(AM,TERM,F('rate_a_pct','첫 번째 연이율(%)','rate'),F('rate_b_pct','두 번째 연이율(%)','rate'),KIND),'calculate_savings_maturity / calculate_deposit_maturity','매달 20만원씩 2년 적금 연 3%와 4% 만기금 비교해줘',(('monthly_contribution_krw 또는 principal_krw',AM.key),('term_months',TERM.key),('annual_rate_pct','rate_a_pct / rate_b_pct')),ASSUME),
}
# Strict compact grammar. Preserve original quotes using character positions.
# No matching merely because a string contains a percentage or finance keyword.
M=r'(?:\d[\d,]*(?:\.\d+)?억\d[\d,]*(?:\.\d+)?(?:천만|백만|십만|만|천)원|\d[\d,]*(?:\.\d+)?(?:억|천만|백만|십만|만|천|백|십)?원)'
D=r'(?:\d{1,2}년\d{1,2}개월|\d{1,3}(?:개월|년|달))'
P=r'\d{1,3}(?:\.\d+)?%'
END=r'(?:은|는|이|가|을|를)?(?:얼마(?:야|예요|인가요|일까요|되나요|인지)?|계산(?:해줘|해주세요|해줄래|해|해볼래)|알려(?:줘|주세요|줄래))?'

def g(key,pattern):return f'(?P<{key}>{pattern})'
def a(key):return g(key,M)
def d(key='term_months'):return g(key,D)+r'(?:동안|간|짜리|만기)?'
def p(key='calculation_rate_pct'):return r'(?:연|금리)?'+g(key,P)+r'(?:에|로)?'
def label(pattern,key):return pattern+r'(?:은|는|이|가|:)?'+a(key)
AMOUNT=r'(?:매달|매월|월)?'+a('calculation_amount_krw')+r'(?:씩|을|를)?'
K=g('calculation_kind',r'적금|예금|예치|저축|납입')
COND=r'(?:에|으로|을|를)?(?:하면|한다면|들면|가입하면|넣으면|넣을때|할때|넣는다면|했을때|할경우|하는경우|할시|이면)'
RESULT=r'(?:이자|만기금액|만기금|만기수령액|수령액|총액|얼마나모이는지)?'+END
PATS=[]
def add(tid,*patterns):PATS.extend((tid,re.compile(x)) for x in patterns)
# Priority: fully explicit interest comparison before the one-rate calculation.
add('fixed_rate_comparison', AMOUNT+d()+K+p('rate_a_pct')+r'(?:와|과|랑|대|vs\.?|,|/)' + p('rate_b_pct')+r'(?:의)?(?:이자|만기금액|만기금|수령액)?(?:을|를)?비교(?:해줘|해주세요|해|해줄래)?')
PRINCIPAL_RESULT = r'(?:이자(?:를)?제외(?:한|하고))?(?:원금|납입원금|총원금|총납입액)' + END
add(
    'savings_principal',
    r'(?:그럼|그러면)?(?:같은금액으로|월납입액은그대로|금액은그대로)(?:기간(?:만|을)?)?'
    + d() + r'(?:으로|로)?(?:늘리면|줄이면|바꾸면|하면)' + PRINCIPAL_RESULT,
    r'(?:매달|매월|월)' + a('monthly_contribution_krw') + r'(?:씩|을|를)?'
    + d() + r'(?:저축|적금|납입|모으)(?:하면|면|한다면|고나면)' + PRINCIPAL_RESULT,
    a('monthly_contribution_krw') + r'씩'
    + d() + r'(?:저축|적금|납입|모으)(?:하면|면)' + PRINCIPAL_RESULT,
)
# Single hypothetical savings/deposit maturity: duration/rate may be absent;
# require an explicit conditional or calculation/question ending.
add('simple_calculation',AMOUNT+p()+d()+K+COND+RESULT,AMOUNT+d()+p()+K+COND+RESULT,AMOUNT+p()+K+COND+RESULT,
    AMOUNT+d()+K+COND+RESULT,d()+AMOUNT+p()+K+COND+RESULT,
    AMOUNT+d()+K+p()+COND+RESULT,AMOUNT+d()+K+p()+r'(?:의)?(?:이자|만기금|수령액)'+END,
    AMOUNT+p()+K+d()+COND+RESULT,AMOUNT+p()+K+d()+r'(?:의)?(?:이자|만기금|수령액)'+END,
    AMOUNT+p()+K+COND+d()+r'(?:뒤|후|지나면)?'+RESULT,
    AMOUNT+p()+d()+K+r'(?:의)?(?:이자|만기금|수령액)'+END,
    AMOUNT+d()+p()+K+r'(?:의)?(?:이자|만기금|수령액)'+END,
    AMOUNT+K+p()+d()+r'(?:뒤|후)?'+RESULT,
    AMOUNT+K+p()+r'(?:의)?(?:이자|만기금|수령액)'+END)
add('deposit_allocation_calculation',label(r'(?:보유자금|전체보유자금|전체자금)','deposit_total_krw')+r'(?:에서|중|,)?'+label(r'비상금','emergency_reserve_krw')+r'(?:을|를)?(?:빼면|제외하면|제외하고|남기면|남기고)(?:예치금|예치가능액|남는금액|남는돈)'+END)
add('loan_payment_calculation',r'(?:대출|대출원금)'+a('loan_principal_krw')+r'(?:을|를|,)?'+p()+d()+g('repayment_method',r'원리금균등|원금균등|만기일시')+r'(?:상환)?(?:하면|한다면|으로|일때)(?:월상환액|월납입액|총이자|상환액)'+END)
INC=label(r'(?:월실수령액|세후월급|세후월소득)','monthly_net_income_krw')
EXP=label(r'(?:월생활비|생활비)','monthly_living_expenses_krw')
DEBT=label(r'(?:월대출상환액|월부채상환액|월상환액)','monthly_debt_payment_krw')
SEP=r'(?:,|이고|고|에)?'
add('cashflow_calculation',INC+SEP+EXP+SEP+DEBT+r'(?:이면|라면|일때)(?:월여유자금|월현금흐름|남는돈|월저축가능액)'+END)
add('net_worth_calculation',label(r'총자산','total_assets_krw')+SEP+label(r'총부채','total_debt_krw')+r'(?:이면|이라면|일때)순자산'+END)
add('debt_burden_calculation',INC+SEP+DEBT+r'(?:이면|이라면|일때)(?:월부채부담률|부채부담률|상환부담률)'+END)
add('housing_gap_calculation',label(r'전세보증금','jeonse_deposit_krw')+SEP+label(r'(?:자기자금|보유자금)','own_funds_krw')+r'(?:이면|이라면|일때)(?:부족액|부족금액|필요자금)'+END)
add('goal_gap_calculation',label(r'(?:목표금액|목표자금)','target_amount_krw')+SEP+label(r'(?:현재자금|현재저축액|보유자금)','available_assets_krw')+r'(?:이면|이라면|일때)(?:부족액|부족금액|필요금액)'+END)


def parse_calculation(question):
    if not isinstance(question,str) or not question.strip() or len(question)>500:return None
    # Do not discard punctuation inside the question; only terminal punctuation.
    positions=[i for i,c in enumerate(question) if not c.isspace()]
    compact=''.join(question[i] for i in positions).rstrip('?!。.')
    from agent.supervisor.context.intake import money,months,fact
    for tid,pattern in PATS:
        m=pattern.fullmatch(compact)
        if not m:continue
        spec=CALCULATIONS[tid];fields={f.key:f for f in spec.fields};facts={}
        for key,raw in m.groupdict().items():
            if raw is None:continue
            start,end=m.span(key);quote=question[positions[start]:positions[end-1]+1]
            kind=fields[key].kind
            if kind=='money':value=money(raw)
            elif kind=='months':value=months(raw)
            elif kind=='rate':value=float(raw[:-1]);value=value if 0<=value<=100 else None
            elif key=='calculation_kind':value='deposit' if raw in ('예금','예치') else 'savings'
            elif key=='repayment_method':value={'원리금균등':'equal_payment','원금균등':'equal_principal','만기일시':'bullet'}[raw]
            else:value=raw
            if value is None:return None
            facts[key]=fact(value,quote)
        if 'calculation_kind' in facts and facts['calculation_kind']['value']=='deposit' and re.search(r'매달|매월|^월|원씩',compact):return None
        return tid,facts
    return None


def valid_calculation(tid, facts):
    """Additional semantic constraints; missing is handled separately."""
    def v(key):return (facts.get(key) or {}).get('value')
    if tid=='deposit_allocation_calculation' and None not in (v('deposit_total_krw'),v('emergency_reserve_krw')) and v('emergency_reserve_krw')>v('deposit_total_krw'):return False
    if tid=='loan_payment_calculation' and (v('loan_principal_krw')==0 or v('repayment_method') not in (None,'equal_payment','equal_principal','bullet')):return False
    if tid=='debt_burden_calculation' and v('monthly_net_income_krw')==0:return False
    if tid in ('simple_calculation','fixed_rate_comparison') and v('calculation_kind') not in (None,'savings','deposit','적금','예금','일시납','월납입'):return False
    return True
