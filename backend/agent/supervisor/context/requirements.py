"""Template input requirements, derived values and conflicts (read-only)."""
import re
from agent.supervisor.planning.tasks.registry import REGISTRY, Requirement
from agent.supervisor.planning.tasks.commands import value
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS,valid_calculation
from agent.supervisor.context.intake import fact

def requirements(tid,question):
    req=list(REGISTRY[tid].requirements)
    if tid=='loan_eligibility':
        if '전세' in question:
            req=[Requirement('jeonse_deposit_krw','전세보증금'),Requirement('own_funds_krw','전세에 사용할 자기자금')]
        else:req=[Requirement('loan_amount_krw','필요 대출액')]
    if tid=='product_policy_combination' and '예금' in question and '적금' not in question:req=list(REGISTRY['deposit_allocation'].requirements)
    return req

def required_user_fields(tid, question):
    """Only mandatory user-sourced intake inputs; profile reads are separate."""
    return tuple(dict.fromkeys(r.field for r in requirements(tid, question)
                               if r.required and r.source == 'user' and r.stage == 'intake'))


def derive(facts,tid,question=""):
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

