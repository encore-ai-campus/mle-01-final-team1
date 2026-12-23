"""적금 시뮬레이션·가입 상품 비교 API.

화면 시뮬레이션이 상담(Fund Agent)과 같은 계산식을 쓰도록, 계산은 Fund Agent 도구
(`calculate_savings_maturity`, `calculate_deposit_maturity`, `estimate_savings_termination`,
`calculate_switch_break_even_rate`)에 그대로 맡긴다. 이 파일은 입력 검증과 응답 모양만 정한다.
"""
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from api.auth import get_current_user
from agent.node_agents.fund_agent.runtime.core import Blocked
from agent.node_agents.fund_agent.tools.consultation import (
    calculate_switch_break_even_rate,
    estimate_savings_termination,
)
from agent.node_agents.fund_agent.tools.deposits import calculate_deposit_maturity, calculate_savings_maturity

router = APIRouter(prefix="/api/simulation", tags=["Simulation"])

MAX_SIM_MONTHS = 120
MAX_SIM_MONEY = 10**12


class SavingsSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monthly_contribution_krw: int = Field(strict=True, ge=0, le=MAX_SIM_MONEY)
    term_months: int = Field(strict=True, ge=1, le=MAX_SIM_MONTHS)
    annual_rate_pct: Decimal = Field(ge=0, le=20)
    interest_type: Literal["simple", "compound"] = "simple"
    # 국내 정기적금은 가입일에 첫 회차를 넣고 매달 같은 날 납입하는 방식이 일반적이다.
    contribution_timing: Literal["beginning", "end"] = "beginning"
    current_savings_krw: int = Field(default=0, strict=True, ge=0, le=MAX_SIM_MONEY)
    tax_rate_pct: Decimal | None = Field(default=None, ge=0, le=100)


def _maturity(body: SavingsSimulationRequest, months: int) -> dict:
    return calculate_savings_maturity({
        "monthly_contribution_krw": body.monthly_contribution_krw,
        "annual_rate_pct": body.annual_rate_pct,
        "term_months": months,
        "interest_type": body.interest_type,
        "contribution_timing": body.contribution_timing,
        # 상담 계산과 같이 월 적립 복리는 월복리만 지원한다.
        "compounds_per_year": 12 if body.interest_type == "compound" else None,
        "tax_rate_pct": body.tax_rate_pct,
    })


def _assumptions(body: SavingsSimulationRequest) -> list[str]:
    interest = "단리" if body.interest_type == "simple" else "월복리"
    timing = "가입일 납입(첫 회차 가입일, 이후 매달 같은 날)" if body.contribution_timing == "beginning" else "매달 말 납입"
    tax = "세전" if body.tax_rate_pct is None else f"세율 {body.tax_rate_pct}% 반영"
    notes = [f"{interest} · {timing} · {tax}", "상담 계산(Fund Agent)과 같은 계산식, 원 단위 반올림"]
    if body.current_savings_krw:
        notes.append("현재 모은 돈은 이자 없이 더함")
    return notes


@router.post("/savings")
def simulate_savings(
    body: SavingsSimulationRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        result = _maturity(body, body.term_months)
        # k개월째 그래프 값 = k개월 만기 적금이라면 받을 금액(같은 계산식). 0개월은 원금만.
        series = [{"month": 0, "principal_krw": body.current_savings_krw, "balance_krw": body.current_savings_krw}]
        for month in range(1, body.term_months + 1):
            point = result if month == body.term_months else _maturity(body, month)
            series.append({
                "month": month,
                "principal_krw": body.current_savings_krw + point["principal_krw"],
                "balance_krw": body.current_savings_krw + point["gross_maturity_krw"],
            })
    except Blocked as exc:
        raise HTTPException(status_code=422, detail=exc.reason) from None

    return {
        "inputs": body.model_dump(mode="json"),
        "maturity": {
            "principal_krw": result["principal_krw"],
            "gross_interest_krw": result["gross_interest_krw"],
            "gross_maturity_krw": result["gross_maturity_krw"],
            "tax_krw": result["tax_krw"],
            "net_interest_krw": result["net_interest_krw"],
            "net_maturity_krw": result["net_maturity_krw"],
        },
        "total_with_current_krw": body.current_savings_krw + result["gross_maturity_krw"],
        "series": series,
        "assumptions": _assumptions(body),
        "warnings": result["warnings"],
    }


# ------------------------------------------------------------------ 가입 상품 유지·교체·해지 비교
class HeldComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    monthly_contribution_krw: int = Field(strict=True, ge=1, le=MAX_SIM_MONEY)
    annual_rate_pct: Decimal = Field(ge=0, le=20)
    contract_term_months: int = Field(strict=True, ge=1, le=MAX_SIM_MONTHS)
    paid_months: int = Field(strict=True, ge=0, le=MAX_SIM_MONTHS)
    # 확인된 해지이율이 없으면 0(환급액 = 납입원금)으로 보수적으로 계산한다.
    early_termination_rate_pct: Decimal = Field(default=Decimal(0), ge=0, le=20)
    new_rate_pct: Decimal = Field(ge=0, le=20)
    horizon_months: int = Field(strict=True, ge=1, le=MAX_SIM_MONTHS)


def _simple_savings(monthly: int, rate: Decimal, months: int) -> dict:
    if months <= 0:
        return {"principal_krw": 0, "gross_maturity_krw": 0}
    return calculate_savings_maturity({
        "monthly_contribution_krw": monthly, "annual_rate_pct": rate, "term_months": months,
        "interest_type": "simple", "contribution_timing": "beginning",
    })


def _redeposit(amount: int, rate: Decimal, months: int) -> int:
    """일시금을 비교 시점까지 새 금리 단리 예금에 둔 금액."""
    if months <= 0 or amount <= 0:
        return amount
    return calculate_deposit_maturity({
        "principal_krw": amount, "annual_rate_pct": rate, "term_months": months, "interest_type": "simple",
    })["gross_maturity_krw"]


def _scenario(key: str, name: str, total: int, principal: int, desc: str) -> dict:
    return {"key": key, "name": name, "total_krw": total, "principal_krw": principal,
            "interest_krw": total - principal, "desc": desc}


@router.post("/held-comparison")
def compare_held_savings(
    body: HeldComparisonRequest,
    current_user: dict = Depends(get_current_user),
):
    m, paid, term, horizon = body.monthly_contribution_krw, body.paid_months, body.contract_term_months, body.horizon_months
    remaining = term - paid
    if remaining <= 0:
        raise HTTPException(status_code=422, detail="이미 만기까지 납입한 상품은 비교할 수 없습니다.")
    if horizon < remaining:
        raise HTTPException(status_code=422, detail=f"평가 기간은 남은 기간({remaining}개월) 이상이어야 합니다.")
    try:
        # 유지: 만기까지 납입 → 만기금은 비교 시점까지 새 금리 예금, 같은 월 납입액은 새 적금으로 이어 납입
        kept = calculate_savings_maturity({
            "monthly_contribution_krw": m, "annual_rate_pct": body.annual_rate_pct, "term_months": term,
            "interest_type": "simple", "contribution_timing": "beginning",
        })
        after = horizon - remaining
        keep_next = _simple_savings(m, body.new_rate_pct, after)
        keep_total = _redeposit(kept["gross_maturity_krw"], body.new_rate_pct, after) + keep_next["gross_maturity_krw"]
        # 해지 환급액(가정 해지이율 기준 추정)
        refund = estimate_savings_termination({
            "monthly_contribution_krw": m, "paid_months": paid,
            "assumed_early_termination_rate_pct": body.early_termination_rate_pct, "contribution_timing": "beginning",
        })["estimated_refund_krw"] if paid else 0
        refund_kept = _redeposit(refund, body.new_rate_pct, horizon)
        # 교체: 지금 해지 → 환급액은 새 금리 예금, 같은 월 납입액으로 새 적금
        swap_new = _simple_savings(m, body.new_rate_pct, horizon)
        swap_total = refund_kept + swap_new["gross_maturity_krw"]
        break_even = calculate_switch_break_even_rate({
            "monthly_contribution_krw": m, "contract_term_months": term, "elapsed_months": paid,
            "annual_rate_pct": body.annual_rate_pct,
            "assumed_early_termination_rate_pct": body.early_termination_rate_pct,
        })
    except Blocked as exc:
        raise HTTPException(status_code=422, detail=exc.reason) from None

    principal = m * (paid + horizon)
    scenarios = [
        _scenario("keep", "유지", keep_total, principal, f"만기({remaining}개월 남음)까지 유지 후 같은 금액을 새 상품으로 이어 납입"),
        _scenario("swap", "교체", swap_total, principal, "지금 해지하고 환급액은 예금, 같은 금액을 새 적금으로 납입"),
        _scenario("cancel", "해지", refund_kept, m * paid, "지금 해지하고 추가 납입 없이 환급액만 예금"),
    ]
    termination_basis = ("해지이율 미확인: 환급액을 납입원금으로 가정(보수적)" if body.early_termination_rate_pct == 0
                         else f"가정 해지이율 연 {body.early_termination_rate_pct}% 기준 추정(실제 해지 정산과 다를 수 있음)")
    return {
        "inputs": body.model_dump(mode="json"),
        "remaining_months": remaining,
        "refund_krw": refund,
        "scenarios": scenarios,
        "break_even_rate_pct": float(break_even["break_even_rate_pct"]),
        "assumptions": [
            "단리 · 가입일 납입 · 세전 · 우대조건·수수료 미반영",
            "만기금·해지 환급액은 비교 시점까지 새 금리 예금에 둔다고 가정",
            termination_basis,
            "상담 계산(Fund Agent)과 같은 계산식, 원 단위 반올림",
        ],
    }
