from copy import deepcopy

import pytest

from agent.profile.profile_agent import run_profile_agent
from agent.profile.profile_change_policy import merge_holding_records


def run(instruction, **kwargs):
    return run_profile_agent({
        "instruction": instruction,
        "is_temporary": False,
        **kwargs,
    })


def test_tc01_consultation_income_extraction():
    result = run("세후 월급 300만 원으로 계산해 줘")

    assert result["changes"] == []
    assert result["extracted_info"][0]["amount_krw"] == 3000000
    assert result["extracted_info"][0]["target_field"] == (
        "financial_profile.monthly_net_income_krw"
    )


def test_tc02_ambiguous_income_not_saved():
    result = run("월급 350만 원으로 저장해 줘")

    assert result["profile"] == {}
    assert result["changes"] == []
    assert result["ambiguities"]
    assert result["extracted_info"][0]["amount_krw"] == 3500000
    assert result["extracted_info"][0]["tax_basis"] == "unknown"


def test_tc03_hypothetical_not_saved():
    result = run("세후 월급 350만 원이라면?")

    assert result["changes"] == []
    assert result["extracted_info"][0]["amount_krw"] == 3500000


def test_tc04_missing_information():
    result = run(
        "매달 얼마를 저축할 수 있어?",
        current_profile={
            "financial_profile": {
                "monthly_net_income_krw": 3000000,
                "monthly_living_expenses_krw": None,
                "monthly_debt_payment_krw": None,
            }
        },
    )

    assert result["missing_info"] == [
        "monthly_living_expenses_krw",
        "monthly_debt_payment_krw",
    ]
    assert result["changes"] == []


def test_tc05_goal_addition_preserves_existing():
    original = {
        "basic_profile": {
            "goals": [
                {
                    "goal_id": "goal_01",
                    "goal_type": "marriage",
                    "target_amount_krw": 50000000,
                    "status": "active",
                }
            ]
        }
    }
    before = deepcopy(original)

    result = run(
        "비상금 1,000만 원 목표도 추가해 줘",
        current_profile=original,
    )

    assert original == before
    assert result["missing_info"] == []
    assert len(result["changes"]) == 1

    change = result["changes"][0]
    assert change["domain"] == "basic"
    assert change["field"] == "goals"

    goals = change["value"]
    assert len(goals) == 2
    assert goals[0] == before["basic_profile"]["goals"][0]
    assert goals[1]["goal_type"] == "emergency_fund"
    assert goals[1]["target_amount_krw"] == 10000000
    assert goals[1]["goal_id"] is None


def test_tc06_net_income_save_candidate():
    result = run("세후 월급 300만 원 저장해 줘")

    assert len(result["changes"]) == 1

    change = result["changes"][0]
    assert change["change_id"].startswith("change_")
    assert change["domain"] == "financial"
    assert change["field"] == "monthly_net_income_krw"
    assert change["value"] == 3000000


def test_tc07_gross_annual_income_save_candidate():
    result = run("세전 연봉 4,500만 원 저장해 줘")

    assert len(result["changes"]) == 1

    change = result["changes"][0]
    assert change["field"] == "annual_gross_income_krw"
    assert change["value"] == 45000000


def test_tc08_gross_monthly_income_not_converted():
    result = run("세전 월급 350만 원 저장해 줘")

    assert result["changes"] == []
    assert result["extracted_info"][0]["amount_krw"] == 3500000
    assert result["extracted_info"][0]["target_field"] is None
    assert result["ambiguities"]

def test_tc09_register_existing_savings_requires_confirmation():
    current_profile = {
        "financial_profile": {
            "holdings": []
        }
    }

    result = run(
        "우리SUPER주거래적금을 등록해 줘",
        current_profile=current_profile,
        change_requested=True,
    )

    # 상품명만으로 실제 가입 계약을 확정하지 않는다.
    assert result["changes"] == []

    # 추가 계약정보 또는 가입 여부 확인이 필요하다.
    assert result["missing_info"]

def test_tc10_savings_registration_preserves_existing():
    existing_holding = {
        "holding_id": "holding_01",
        "product_type": "deposit",
        "product_name": "기존 정기예금",
        "status": "active",
    }

    current_profile = {
        "financial_profile": {
            "holdings": [existing_holding],
        }
    }

    before = deepcopy(current_profile)

    result = run(
        "우리SUPER주거래적금에 실제 가입했고 매달 30만 원씩 납입 중이야. 등록해 줘",
        current_profile=current_profile,
        change_requested=True,
    )

    # 서버의 계약 확인 및 ID 발급 전에는 변경 후보를 만들지 않는다.
    assert result["changes"] == []

    # 추가 확인이 필요함을 표시한다.
    assert "financial_profile.holdings" in result["missing_info"]

    # 기존 금융상품 정보가 변경되면 안 된다.
    assert current_profile == before

def test_tc11_merge_holdings_preserves_existing():
    existing = [
        {
            "holding_id": "holding_01",
            "product_type": "deposit",
            "product_name": "기존 정기예금",
            "status": "active",
        }
    ]

    new_holding = {
        "holding_id": "holding_02",
        "product_type": "installment_savings",
        "product_name": "우리SUPER주거래적금",
        "monthly_contribution_krw": 300000,
        "status": "active",
    }

    before = deepcopy(existing)

    result = merge_holding_records(
        existing,
        new_holding,
    )

    assert len(result) == 2
    assert result[0] == existing[0]
    assert result[1] == new_holding
    assert existing == before


def test_tc12_reject_duplicate_holding_id():
    existing = [
        {
            "holding_id": "holding_01",
            "product_type": "deposit",
            "product_name": "기존 정기예금",
            "status": "active",
        }
    ]

    duplicate = {
        "holding_id": "holding_01",
        "product_type": "installment_savings",
        "product_name": "우리SUPER주거래적금",
        "status": "active",
    }

    with pytest.raises(ValueError):
        merge_holding_records(existing, duplicate)

def test_tc13_update_holding_preserves_other_records():
    existing = [
        {
            "holding_id": "holding_01",
            "product_type": "deposit",
            "product_name": "기존 정기예금",
            "status": "active",
        },
        {
            "holding_id": "holding_02",
            "product_type": "installment_savings",
            "product_name": "우리SUPER주거래적금",
            "monthly_contribution_krw": 300000,
            "status": "active",
        },
    ]

    before = deepcopy(existing)

    updated = merge_holding_records(
        existing,
        {
            "holding_id": "holding_02",
            "monthly_contribution_krw": 400000,
        },
        operation="update",
    )

    assert len(updated) == 2
    assert updated[0] == existing[0]
    assert updated[1]["monthly_contribution_krw"] == 400000
    assert updated[1]["product_name"] == "우리SUPER주거래적금"
    assert existing == before

def test_tc14_hypothetical_termination_does_not_change_profile():
    current_profile = {
        "financial_profile": {
            "holdings": [
                {
                    "holding_id": "holding_01",
                    "product_type": "installment_savings",
                    "product_name": "푸른 정기적금",
                    "monthly_contribution_krw": 300000,
                    "status": "active",
                }
            ]
        }
    }

    before = deepcopy(current_profile)

    result = run(
        "기존 푸른 정기적금을 해지하면 어떻게 될까?",
        current_profile=current_profile,
        is_temporary=True,
    )

    # 가상 해지는 실제 프로필 변경 후보를 만들지 않는다.
    assert result["changes"] == []

    # 기존 계약은 active 상태 그대로 유지한다.
    assert current_profile == before

def test_tc15_merge_liabilities_preserves_existing():
    from agent.profile.profile_change_policy import merge_liability_records

    existing = [
        {
            "liability_id": "loan_01",
            "liability_type": "credit_loan",
            "balance_krw": 5000000,
            "status": "active",
        }
    ]

    new_liability = {
        "liability_id": "loan_02",
        "liability_type": "rent_loan",
        "balance_krw": 10000000,
        "monthly_payment_krw": 150000,
        "status": "active",
    }

    before = deepcopy(existing)

    result = merge_liability_records(
        existing,
        new_liability,
        operation="create",
    )

    assert len(result) == 2
    assert result[0] == existing[0]
    assert result[1] == new_liability
    assert existing == before

def test_tc16_merge_policy_benefits_preserves_existing():
    from agent.profile.profile_change_policy import merge_policy_benefit_records

    existing = [
        {
            "enrollment_id": "policy_01",
            "policy_name": "기존 청년 지원정책",
            "status": "receiving",
            "amount_krw": 200000,
        }
    ]

    new_benefit = {
        "enrollment_id": "policy_02",
        "policy_name": "신규 청년 지원정책",
        "status": "approved",
        "amount_krw": None,
    }

    before = deepcopy(existing)

    result = merge_policy_benefit_records(
        existing,
        new_benefit,
        operation="create",
    )

    assert len(result) == 2
    assert result[0] == existing[0]
    assert result[1] == new_benefit
    assert existing == before

    # 승인됐다고 실제 지급받는 상태로 바꾸면 안 된다.
    assert result[1]["status"] == "approved"