"""한 시나리오의 월별 현금·기타자산·신규 금융상품·부채를 분리한 원장 계산."""
from __future__ import annotations
from typing import Literal
from pydantic import Field, model_validator, StrictBool
from ..runtime.core import Input, Money, Months, Blocked, fund_tool, TrueOnly
from .deposits import DepositInput, SavingsInput, calculate_deposit_maturity, calculate_savings_maturity
from .loans import LoanInput, calculate_loan_schedule
from .benefits import BenefitInput, benefit_months


class ExistingDebtMonth(Input):
    month: Months
    principal_krw: Money
    interest_krw: Money


class PlannedDeposit(Input):
    position_id: str = Field(min_length=1)
    start_month: Months
    terms: DepositInput
    included_effect_ids: list[str] = Field(default_factory=list)


class PlannedSavings(Input):
    position_id: str = Field(min_length=1)
    start_month: Months
    terms: SavingsInput
    included_effect_ids: list[str] = Field(default_factory=list)


class PlannedLoan(Input):
    position_id: str = Field(min_length=1)
    start_month: Months
    terms: LoanInput
    included_effect_ids: list[str] = Field(default_factory=list)


class OneTimeFlow(Input):
    event_id: str = Field(min_length=1)
    month: Months
    amount_krw: Money
    kind: Literal['expense', 'asset_transfer', 'debt_prepayment']
    # asset_transfer: 보증금 등 현금에서 기타 자산으로 이동. 부채 상환은 기존 부채 원금 차감.


class ProjectionInput(Input):
    horizon_months: Months
    total_assets_krw: Money
    available_assets_krw: Money
    total_debt_krw: Money
    monthly_net_income_krw: Money
    monthly_living_expenses_krw: Money
    monthly_debt_payment_krw: Money
    existing_monthly_contribution_krw: Money
    # 미확인 기존 대출 일정은 명시적 누락으로 남긴다. 0 부채인 경우 [] 가능.
    existing_debt_schedule: list[ExistingDebtMonth] | None = None
    additional_monthly_expense_krw: Money = 0
    eligible_expense_monthly_krw: Money | None = None
    deposits: list[PlannedDeposit] = Field(default_factory=list,max_length=20)
    savings: list[PlannedSavings] = Field(default_factory=list,max_length=20)
    loans: list[PlannedLoan] = Field(default_factory=list,max_length=20)
    benefits: list[BenefitInput] = Field(default_factory=list,max_length=20)
    events: list[OneTimeFlow] = Field(default_factory=list,max_length=100)
    include_assumed_benefits: StrictBool = False
    amount_basis: Literal['gross','net']
    # 가용자산 외 기존 자산의 평가금액을 일정하게 유지하는 명시적 모형.
    assume_other_assets_constant: TrueOnly

    @model_validator(mode='after')
    def consistency(self):
        if self.available_assets_krw>self.total_assets_krw:
            raise ValueError('가용자산이 총자산을 초과합니다.')
        if self.total_debt_krw==0 and self.monthly_debt_payment_krw>0:
            raise ValueError('부채 0원과 월 상환액 양수가 충돌합니다.')
        ids=[p.position_id for p in self.deposits+self.savings+self.loans]+[e.event_id for e in self.events]
        if len(set(ids))!=len(ids): raise ValueError('거래/상품 ID 중복')
        effects=[e for p in self.deposits+self.savings+self.loans for e in p.included_effect_ids]+[b.effect_id for b in self.benefits]
        if len(set(effects))!=len(effects): raise ValueError('동일 정책/이자 혜택 중복 반영')
        if len({b.benefit_id for b in self.benefits})!=len(self.benefits): raise ValueError('동일 지원혜택 ID 중복')
        if any(p.start_month>self.horizon_months for p in self.deposits+self.savings+self.loans) or any(e.month>self.horizon_months for e in self.events):
            raise ValueError('평가 기간 밖 거래는 별도 계획으로 처리해야 합니다.')
        return self


@fund_tool('projection')
def project_future_assets(data: ProjectionInput) -> dict:
    """단일 시나리오 월별 원장. 납입/만기 원금은 자산 간 이동, 대출 실행은 자산·부채 동시 증가, 원금 상환은 부채 감소. 현금 지원·지출 보전·이자를 각각 한 번 반영. 평가 종료 전 미만기 상품은 납입 원금으로 표시한다."""
    horizon=data.horizon_months
    existing=data.total_debt_krw
    if existing and data.existing_debt_schedule is None:
        raise Blocked(['existing_debt_schedule'],'기존 대출의 월별 원금/이자 분리가 필요합니다. 월 상환액 전체를 비용으로 간주할 수 없습니다.',source='profile')
    old={}
    for row in data.existing_debt_schedule or []:
        if row.month in old: raise Blocked(['existing_debt_schedule'],'월별 기존 상환 내역 중복')
        old[row.month]=row
    if not existing and any(r.principal_krw or r.interest_krw for r in old.values()):
        raise Blocked(['existing_debt_schedule'],'기존 부채 잔액과 상환 일정 충돌')
    if existing and 1 in old and old[1].principal_krw+old[1].interest_krw!=data.monthly_debt_payment_krw:
        raise Blocked(['existing_debt_schedule','monthly_debt_payment_krw'],'첫 달 상환 일정과 확인된 기존 월 상환액 불일치')
    benefit_schedules=[(b,benefit_months(b,horizon,data.include_assumed_benefits)) for b in data.benefits]
    if any(b.delivery_type=='expense_offset' and payments for b,payments in benefit_schedules):
        if data.eligible_expense_monthly_krw is None:
            raise Blocked(['eligible_expense_monthly_krw'],'지출 보전 대상이 되는 확인된 월 지출액이 필요합니다.',source='policy')
        if data.eligible_expense_monthly_krw>data.monthly_living_expenses_krw+data.additional_monthly_expense_krw:
            raise Blocked(['eligible_expense_monthly_krw'],'지원 대상 지출이 전체 지출을 초과합니다.')
    products=[]; warnings=['세전 자산 예측: 세금 차감하지 않음'] if data.amount_basis=='gross' else []
    basis='net_maturity_krw' if data.amount_basis=='net' else 'gross_maturity_krw'
    for p in data.deposits+data.savings:
        result=(calculate_deposit_maturity(p.terms) if isinstance(p,PlannedDeposit) else calculate_savings_maturity(p.terms))
        if result[basis] is None:
            raise Blocked(['tax_rate_pct'],'세후 자산 예측에 상품 세율이 필요합니다.')
        products.append((p,result[basis],result['principal_krw']))
        warnings.extend(result['warnings'])
    loan_schedules=[]
    for p in data.loans:
        if p.terms.fees_krw is None:
            raise Blocked(['fees_krw'],'통합 자산 계산에는 신규 대출 부대비용 확인이 필요합니다.')
        r=calculate_loan_schedule(p.terms)
        loan_schedules.append((p,r['schedule']));warnings.extend(r['warnings'])
    cash=data.available_assets_krw; other=data.total_assets_krw-cash
    positions={}; new_debts={}; rows=[]; all_support=all_offset=all_interest=all_loan_interest=0
    opening_net=data.total_assets_krw-data.total_debt_krw
    net_flow=0; first_deficit=None
    for month in range(1,horizon+1):
        # 월초 자금 배정과 월말 흐름을 분리해 미래 월급을 월초 납입에 당겨 쓰지 않는다.
        income=data.monthly_net_income_krw
        expense=data.monthly_living_expenses_krw+data.additional_monthly_expense_krw
        support=sum(s.get(month,0) for b,s in benefit_schedules if b.delivery_type=='cash')
        offset=min(data.eligible_expense_monthly_krw or 0,sum(s.get(month,0) for b,s in benefit_schedules if b.delivery_type=='expense_offset'))
        restricted=sum(s.get(month,0) for b,s in benefit_schedules if b.delivery_type in {'restricted','noncash'})
        loan_interest=principal_paid=fees=0; product_interest=0
        for p,s in loan_schedules:
            if p.start_month==month:
                cash+=p.terms.principal_krw-p.terms.fees_krw;new_debts[p.position_id]=p.terms.principal_krw;fees+=p.terms.fees_krw
        for e in (e for e in data.events if e.month==month):
            cash-=e.amount_krw
            if e.kind=='asset_transfer': other+=e.amount_krw
            elif e.kind=='debt_prepayment':
                if e.amount_krw>existing: raise Blocked(['events','existing_debt_schedule'],'조기상환이 잔여 기존 부채를 초과합니다.')
                existing-=e.amount_krw;principal_paid+=e.amount_krw
            else: fees+=e.amount_krw
        for p,maturity,principal in products:
            if p.start_month<=month<p.start_month+p.terms.term_months:
                if isinstance(p,PlannedDeposit): contribution=p.terms.principal_krw if p.start_month==month else 0
                else: contribution=p.terms.monthly_contribution_krw if p.terms.contribution_timing=='beginning' else 0
                cash-=contribution;positions[p.position_id]=positions.get(p.position_id,0)+contribution
        if cash<0 and first_deficit is None: first_deficit={'month':month,'phase':'beginning','cash_deficit_krw':-cash}
        # 월말 수입/지원/생활비. 지출 보전은 해당 월 지출까지만 적용한다.
        cash+=income+support-expense+offset
        all_support+=support;all_offset+=offset
        if existing:
            r=old.get(month)
            if r is None: raise Blocked(['existing_debt_schedule'],'기존 잔여 부채가 있는 월의 상환 일정 누락',source='profile')
            if r.principal_krw>existing: raise Blocked(['existing_debt_schedule'],'기존 상환 원금이 잔액을 초과합니다.')
            existing-=r.principal_krw;cash-=r.principal_krw+r.interest_krw;principal_paid+=r.principal_krw;loan_interest+=r.interest_krw
        elif month in old and (old[month].principal_krw or old[month].interest_krw):
            raise Blocked(['existing_debt_schedule'],'상환 완료 후 기존 상환 일정이 남아 있습니다.')
        for p,s in loan_schedules:
            idx=month-p.start_month
            if 0<=idx<len(s):
                r=s[idx];new_debts[p.position_id]=r['remaining_debt_krw'];cash-=r['payment_krw'];principal_paid+=r['principal_krw'];loan_interest+=r['interest_krw']
        cash-=data.existing_monthly_contribution_krw;other+=data.existing_monthly_contribution_krw
        for p,maturity,principal in products:
            idx=month-p.start_month
            if 0<=idx<p.terms.term_months:
                if isinstance(p,PlannedSavings) and p.terms.contribution_timing=='end':
                    cash-=p.terms.monthly_contribution_krw;positions[p.position_id]+=p.terms.monthly_contribution_krw
                if idx==p.terms.term_months-1:
                    if positions.pop(p.position_id)!=principal: raise ArithmeticError('상품 원금 불일치')
                    cash+=maturity;product_interest+=maturity-principal
        if cash<0 and first_deficit is None: first_deficit={'month':month,'phase':'end','cash_deficit_krw':-cash}
        # 현금 음수는 실제 계좌 잔액이 아니라 미조달 부족액. 실제 자산과 혼동하지 않는다.
        debt=existing+sum(new_debts.values())
        assets=cash+other+sum(positions.values())
        net=assets-debt
        net_flow+=income+support-expense+offset+product_interest-loan_interest-fees
        if net!=opening_net+net_flow: raise ArithmeticError('순자산 보존 검증 실패')
        all_interest+=product_interest;all_loan_interest+=loan_interest
        rows.append({'month':month,'cash_krw':cash,'other_assets_krw':other,'unmatured_principal_krw':sum(positions.values()),
                     'projected_total_assets_krw':assets,'total_debt_krw':debt,'net_worth_krw':net,
                     'income_krw':income,'living_expenses_krw':expense,'cash_support_krw':support,'expense_offset_krw':offset,
                     'restricted_or_noncash_krw':restricted,'loan_principal_paid_krw':principal_paid,'loan_interest_krw':loan_interest,
                     'product_interest_krw':product_interest,'fees_and_one_time_expenses_krw':fees})
    if first_deficit: warnings.append('중간 자금 부족 발생: 음수 현금은 미조달 부족액이며 계획의 실행 가능성이 확인되지 않았습니다.')
    if positions: warnings.append('미만기 상품은 납입 원금만 자산에 포함; 평가일 해지 환급액/미수이자는 별도 확인 필요.')
    if any(b.status=='assumed' for b in data.benefits): warnings.append('가정 지원금 포함; 지급 확정 아님.')
    last=rows[-1]
    return {'horizon_months':horizon,'amount_basis':data.amount_basis,'opening_net_worth_krw':opening_net,'projected_total_assets_krw':last['projected_total_assets_krw'],
            'projected_total_debt_krw':last['total_debt_krw'],'projected_net_worth_krw':last['net_worth_krw'],'ending_cash_krw':last['cash_krw'],
            'total_cash_support_krw':all_support,'total_expense_offset_krw':all_offset,'total_product_interest_krw':all_interest,
            'total_loan_interest_krw':all_loan_interest,'first_cash_deficit':first_deficit,'feasible':first_deficit is None,
            'schedule':rows,'warnings':list(dict.fromkeys(warnings)),
            'assumptions':['월초 상품 가입·일회성 거래, 월말 소득/생활비/지원/상환/만기 정산', '기존 기타 자산 평가액 고정, 기존 저축 납입은 기타 자산으로 이동', '자동 재예치 없음, 미만기 상품은 원금 기준, 지출 보전은 확인된 적격 지출 범위', '기존 대출 일정은 조기상환을 이미 반영한 일정이어야 함', f'{data.amount_basis} 기준']}
