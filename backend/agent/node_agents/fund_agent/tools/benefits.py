"""정책 금액·지급 시점·제한을 정규화한 경우에만 재무 효과 산출."""
from __future__ import annotations
from typing import Literal
from pydantic import Field, model_validator, StrictBool
from ..runtime.core import Input, Money, Months, Blocked, fund_tool


class BenefitInput(Input):
    benefit_id: str = Field(min_length=1)
    amount_krw: Money
    frequency: Literal['once', 'monthly']
    start_month: Months
    payment_count: Months
    delivery_type: Literal['cash', 'expense_offset', 'restricted', 'noncash']
    status: Literal['confirmed', 'assumed', 'ineligible', 'needs_check']
    effect_id: str = Field(min_length=1, description='동일 경제 효과의 고유 키. 이자 우대와 지원금 중복 반영 방지.')
    evidence_refs: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def check_once(self):
        if self.frequency == 'once' and self.payment_count != 1:
            raise ValueError('일회성 지원은 payment_count=1이어야 합니다.')
        if self.start_month + self.payment_count - 1 > 600:
            raise ValueError('지원 기간 상한 초과')
        return self


class BenefitCalculationInput(Input):
    benefit: BenefitInput
    horizon_months: Months
    include_assumed: StrictBool = False


def benefit_months(b: BenefitInput, horizon: int, include_assumed: bool) -> dict[int,int]:
    if b.status == 'ineligible':
        return {}
    if b.status == 'needs_check' or (b.status == 'assumed' and not include_assumed):
        raise Blocked(['benefit.status'], '지원 자격·지급 조건 미확인: 실제/계획 자금으로 자동 합산할 수 없습니다.', source='policy')
    return {m:b.amount_krw for m in range(b.start_month,min(horizon,b.start_month+b.payment_count-1)+1)}


@fund_tool('benefits')
def calculate_policy_benefit(data: BenefitCalculationInput) -> dict:
    """현금·지출 보전·제한적 혜택을 분리한다. 제한 포인트/서비스는 현금자산으로 더하지 않는다. 가정 지원은 명시적 허용 필요."""
    b = data.benefit
    payments = benefit_months(b,data.horizon_months,data.include_assumed)
    amount = sum(payments.values())
    return {'benefit_id':b.benefit_id,'effect_id':b.effect_id,'benefit_status':b.status,
            'delivery_type':b.delivery_type,'nominal_benefit_krw':amount,
            'cash_support_krw':amount if b.delivery_type == 'cash' else 0,
            'expense_offset_limit_krw':amount if b.delivery_type == 'expense_offset' else 0,
            'restricted_or_noncash_krw':amount if b.delivery_type in {'restricted','noncash'} else 0,
            'schedule':[{'month':m,'amount_krw':v} for m,v in payments.items()],
            'evidence_refs':b.evidence_refs,
            'warnings':['가정한 지원이며 실제 지급되지 않음'] if b.status == 'assumed' else []}
