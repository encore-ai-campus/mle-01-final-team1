"""적금 시뮬레이션 API.

화면 시뮬레이션이 상담(Fund Agent)과 같은 계산식을 쓰도록, 계산은
`calculate_savings_maturity`에 그대로 맡긴다. 이 파일은 입력 검증과 응답 모양만 정한다.
"""
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from api.auth import get_current_user
from agent.node_agents.fund_agent.runtime.core import Blocked
from agent.node_agents.fund_agent.tools.deposits import calculate_savings_maturity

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
