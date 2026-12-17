"""Template input requirements, derived values and conflicts (read-only)."""
import re
from agent.supervisor.planning.tasks.registry import REGISTRY, Requirement
from agent.supervisor.planning.tasks.commands import value
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS,valid_calculation

def goal_mode(question):
    # A reverse-period request must not be treated as a fixed-horizon goal.
    if re.search(r'이자(?:까지|도)?\s*포함|금리(?:를|까지)?\s*반영|복리\s*(?:기준|포함|로)|세후\s*(?:기준|목표)',question):
        return 'interest_unverified'
    if re.search(r'얼마나\s*걸|몇\s*(?:개월|년)\s*(?:걸|필요|저축해야)|언제쯤\s*(?:모|달성)',question):
        return 'period'
    if re.search(r'(?:가능|달성할\s*수|모을\s*수)',question) and re.search(r'(?:매달|매월|월)\s*\d',question):
        return 'feasibility'
    return 'contribution'


def committed_deposit(question):
    # Do not infer that the entire balance is an earmarked deposit.
    return bool(re.search(r'\d[\d,.]*\s*(?:억|천만|백만|십만|만|천)?\s*원?\s*(?:을|를)?\s*(?:예치|정기예금에\s*(?:넣|가입)|예금에\s*(?:넣|가입))',question) and not re.search(r'비상금|전체|보유자금|가진\s*돈|여유자금',question))


def requirements(tid,question):
    from agent.supervisor.planning.scoped_execution import SUPPORTED, requested_fields
    if tid in SUPPORTED:
        return [Requirement(k, f.label, f.kind, 'calculation', f.required) for k, f in requested_fields(tid, question)]
    req=list(REGISTRY[tid].requirements)
    if tid=='loan_eligibility':
        # Eligibility itself does not require an amount. Only a request for
        # the funding gap makes both components mandatory; quoted amounts stay
        # optional for a general eligibility lookup.
        gap = '전세' in question and bool(re.search(r'부족(?:액|금액|자금)|얼마(?:를|나)?\s*(?:빌려|대출받아)|필요(?:한)?\s*대출액', question))
        req=[Requirement('loan_amount_krw','필요 대출액',required=False)]
        if '전세' in question:
            req += [Requirement('jeonse_deposit_krw','전세보증금',required=gap),
                    Requirement('own_funds_krw','전세에 사용할 자기자금',required=gap)]
    if tid=='product_policy_combination' and '예금' in question and '적금' not in question:req=list(REGISTRY['deposit_allocation'].requirements)
    if tid == 'financial_goal':
        mode=goal_mode(question)
        if mode == 'period':
            req=[r for r in req if r.field not in {'horizon_months','monthly_budget_krw'}]
            req += [Requirement('monthly_contribution_krw','목표에 납입할 월 저축액'), Requirement('max_months','검토할 최대 기간','months')]
        elif mode == 'feasibility':
            req += [Requirement('monthly_contribution_krw','목표에 납입할 월 저축액')]
    if (tid=='deposit_allocation' or (tid=='product_policy_combination' and '예금' in question and '적금' not in question)) and committed_deposit(question):
        req=[Requirement('deposit_principal_krw','확정 예치 예정 원금'),Requirement('term_months','희망 예치 기간','months')]
    return req

def required_user_fields(tid, question):
    """Only mandatory user-sourced intake inputs; profile reads are separate."""
    return tuple(dict.fromkeys(r.field for r in requirements(tid, question)
                               if r.required and r.source == 'user' and r.stage == 'intake'))


def derive(facts,tid,question=""):
    from agent.supervisor.context.intake import fact
    v=lambda k:value(facts,k)
    def derived(k,x,quote):
        if k not in facts:facts[k]=fact(x,quote,'derived')
    if tid in ('deposit_allocation','product_policy_combination'):
        a,b,c=v('deposit_total_krw'),v('emergency_reserve_krw'),v('deposit_principal_krw')
        if type(a) is int and type(c) is int and 0<=c<=a:derived('emergency_reserve_krw',a-c,'전체자금 - 예치금')
        if type(a) is int and type(b) is int and 0<=b<=a:derived('deposit_principal_krw',a-b,'전체자금 - 비상금')
        if type(b) is int and type(c) is int:derived('deposit_total_krw',b+c,'비상금 + 예치금')
    if tid=='loan_eligibility':
        a,b=v('jeonse_deposit_krw'),v('own_funds_krw')
        if type(a) is int and type(b) is int:derived('loan_amount_krw',max(0,a-b),'보증금 - 자기자금')
    if tid in ('maintain_and_add','contract_switch','policy_switch'):
        a,b=v('contract_monthly_krw'),v('contract_elapsed_months')
        # Not every historical payment is made; only derive for explicit regular-paid user statements.
        if type(a) is int and type(b) is int and 'contract_principal_krw' not in facts and 'contract_monthly_krw' in facts and 'contract_elapsed_months' in facts and not re.search(r'미납|연체|누락|건너뛰|납입하지|납입하지\s*못|불규칙|자유적립',question):
            # Derivation is a labeled scenario assumption, not a verified bank balance.
            derived('contract_principal_krw',a*b,'매월 동일 납입 가정: 월 납입액 x 경과개월')

def conflicts(facts,tid):
    v=lambda k:value(facts,k);conflicts=[]
    if tid=='deposit_allocation' or (tid=='product_policy_combination' and v('deposit_total_krw') is not None):
        a,b,c=v('deposit_total_krw'),v('emergency_reserve_krw'),v('deposit_principal_krw')
        if type(a) is int and type(b) is int and (b>a or (type(c) is int and a!=b+c)):
            conflicts.append(('emergency_reserve_krw','전체 보유자금·비상금·예치금의 합계가 맞지 않습니다. 비상금을 다시 확인해 주세요.'))
    if tid in ('maintain_and_add','contract_switch','deposit_switch','policy_switch'):
        a,b=v('contract_term_months'),v('contract_elapsed_months')
        if type(a) is int and type(b) is int and b>a:conflicts.append(('contract_elapsed_months','납입 기간이 전체 계약기간보다 깁니다. 경과 기간을 다시 확인해 주세요.'))
    if tid in CALCULATIONS and not valid_calculation(tid,facts):
        field={"deposit_allocation_calculation":"emergency_reserve_krw","loan_payment_calculation":"loan_principal_krw","debt_burden_calculation":"monthly_net_income_krw"}.get(tid,"calculation_kind")
        conflicts.append((field,"입력한 계산 조건이 유효하지 않습니다. 값을 확인해 주세요."))
    return conflicts

