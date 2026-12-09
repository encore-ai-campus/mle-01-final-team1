
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.auth import get_current_user
from agent.profile.profile_approval_service import ProfileApprovalService


router = APIRouter(
    prefix="/api/profile",
    tags=["Profile"],
)


class ChangeRequestBody(BaseModel):
    field: Literal[
        "monthly_net_income_krw",
        "annual_gross_income_krw",
        "monthly_living_expenses_krw",
        "reported_monthly_savings_capacity_krw",
        "total_assets_krw",
        "available_assets_krw",
        "total_debt_krw",
        "monthly_debt_payment_krw",
        "holdings",
        "liabilities",
        "policy_benefits",
    ]
    value: Any
    expected_version: int = Field(ge=1)
    operation: Literal["create", "update"] = "update"


@router.post("/changes", status_code=201)
def create_profile_change(
    request: ChangeRequestBody,
    current_user: dict = Depends(get_current_user),
):
    service = ProfileApprovalService(
        authenticated_user_id=current_user["user_id"]
    )

    try:
        return service.create_change_request(
            field=request.field,
            value=request.value,
            expected_version=request.expected_version,
            operation=request.operation,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from None


@router.post("/changes/{change_id}/approve")
def approve_profile_change(
    change_id: UUID,
    current_user: dict = Depends(get_current_user),
):
    service = ProfileApprovalService(
        authenticated_user_id=current_user["user_id"]
    )

    try:
        return service.approve_change_request(
            change_id=str(change_id)
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from None


@router.get("/changes/{change_id}")
def get_profile_change(
    change_id: UUID,
    current_user: dict = Depends(get_current_user),
):
    service = ProfileApprovalService(
        authenticated_user_id=current_user["user_id"]
    )

    try:
        return service.get_change_request(str(change_id))
    except ValueError:
        raise HTTPException(
            status_code=404,
            detail="변경 요청을 찾을 수 없습니다.",
        ) from None


@router.post("/changes/{change_id}/reject")
def reject_profile_change(
    change_id: UUID,
    current_user: dict = Depends(get_current_user),
):
    service = ProfileApprovalService(
        authenticated_user_id=current_user["user_id"]
    )

    try:
        return service.reject_change_request(
            change_id=str(change_id)
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from None


class InitialProfileBody(BaseModel):
    domain: Literal["basic", "financial"]
    field: str
    value: Any


class BasicProfileChangeBody(BaseModel):
    field: str
    value: Any
    expected_version: int = Field(ge=1)


class GoalChangeBody(BaseModel):
    goal: dict[str, Any]
    expected_version: int = Field(ge=1)
    operation: Literal["create", "update"] = "create"


class GoalReplacementBody(BaseModel):
    goals: list[dict[str, Any]]
    expected_version: int = Field(ge=1)


@router.post("/initial", status_code=201)
def create_initial_profile(
    request: InitialProfileBody,
    current_user: dict = Depends(get_current_user),
):
    service = ProfileApprovalService(current_user["user_id"])

    try:
        return service.create_initial_profile_request(
            domain=request.domain,
            field=request.field,
            value=request.value,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/basic/changes", status_code=201)
def create_basic_profile_change(
    request: BasicProfileChangeBody,
    current_user: dict = Depends(get_current_user),
):
    service = ProfileApprovalService(current_user["user_id"])

    try:
        return service.create_basic_profile_change_request(
            field=request.field,
            value=request.value,
            expected_version=request.expected_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/goals/changes", status_code=201)
def create_goal_change(
    request: GoalChangeBody,
    current_user: dict = Depends(get_current_user),
):
    service = ProfileApprovalService(current_user["user_id"])

    try:
        return service.create_goal_change_request(
            goal=request.goal,
            expected_version=request.expected_version,
            operation=request.operation,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/goals/changes/replace", status_code=201)
def replace_goals(
    request: GoalReplacementBody,
    current_user: dict = Depends(get_current_user),
):
    service = ProfileApprovalService(current_user["user_id"])

    try:
        return service.create_goal_replacement_change_request(
            goals=request.goals,
            expected_version=request.expected_version,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


from sqlalchemy import select
from services.database import SessionLocal
from agent.profile.profile_approval_service import (
    basic_profiles,
    financial_profiles,
)


@router.get("/me")
def get_my_profile(
    current_user: dict = Depends(get_current_user),
):
    """로그인한 사용자의 기본·금융 프로필을 조회한다."""
    user_id = current_user["user_id"]

    with SessionLocal() as db:
        basic = db.execute(
            select(basic_profiles())
            .where(basic_profiles().c.user_id == user_id)
        ).mappings().one_or_none()

        financial = db.execute(
            select(financial_profiles())
            .where(financial_profiles().c.user_id == user_id)
        ).mappings().one_or_none()

    return {
        "basic_profile": dict(basic) if basic else None,
        "financial_profile": dict(financial) if financial else None,
    }
