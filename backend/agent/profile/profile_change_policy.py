
from typing import Any
from uuid import uuid4


def build_income_changes(
    extracted_info: list[dict[str, Any]],
    *,
    change_requested: bool,
    is_temporary: bool,
    current_profile: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Create income change proposals without writing to the DB.

    - Require an approved proposal-generation path.
    - Never propose hypothetical values.
    - Support only mapped income fields.
    - Skip values already present in the profile.
    """

    if not change_requested or is_temporary:
        return []

    financial = (current_profile or {}).get("financial_profile") or {}

    supported_fields = {
        "financial_profile.monthly_net_income_krw",
        "financial_profile.annual_gross_income_krw",
    }

    changes = []
    seen = {}

    for fact in extracted_info:
        target_field = fact.get("target_field")

        if target_field not in supported_fields:
            continue

        amount = fact.get("amount_krw")

        if type(amount) is not int or amount < 0:
            raise ValueError("Invalid income amount")

        if target_field in seen:
            if seen[target_field] != amount:
                raise ValueError("Conflicting income values")
            continue

        seen[target_field] = amount

        field = target_field.split(".", 1)[1]

        # Skip proposals when the DB already contains the same value.
        existing_value = financial.get(field)

        if type(existing_value) is int and existing_value == amount:
            continue

        changes.append({
            "change_id": f"change_{uuid4().hex}",
            "domain": "financial",
            "field": field,
            "value": amount,
        })

    return changes

from copy import deepcopy

from agent.supervisor.tools.profile_fields import validate_profile


def merge_holding_records(
    existing: list[dict[str, Any]],
    new_holding: dict[str, Any],
    *,
    operation: str = "create",
) -> list[dict[str, Any]]:
    """명시적인 등록/수정 작업에 따라 기존 계약 목록을 안전하게 병합한다."""

    if operation not in {"create", "update"}:
        raise ValueError("operation must be create or update")

    if not isinstance(existing, list):
        raise ValueError("Existing holdings must be a list")

    if not isinstance(new_holding, dict):
        raise ValueError("Holding must be a dictionary")

    validate_profile("financial_profile", {"holdings": existing})

    holding_id = new_holding.get("holding_id")

    if not isinstance(holding_id, str) or not holding_id.strip():
        raise ValueError("Valid holding_id is required")

    result = deepcopy(existing)

    matching_index = next(
        (
            index
            for index, holding in enumerate(result)
            if holding["holding_id"] == holding_id
        ),
        None,
    )

    if operation == "create":
        if matching_index is not None:
            raise ValueError("Duplicate holding_id")

        validate_profile(
            "financial_profile",
            {"holdings": [new_holding]},
        )

        result.append(deepcopy(new_holding))
        return result

    # update: 존재하는 계약만 수정한다.
    if matching_index is None:
        raise ValueError("Unknown holding_id")

    updated = {
        **result[matching_index],
        **deepcopy(new_holding),
    }

    # 기존 계약의 핵심 식별 정보는 수정할 수 없다.
    if updated["product_type"] != result[matching_index]["product_type"]:
        raise ValueError("Cannot change product_type of existing holding")

    validate_profile(
        "financial_profile",
        {"holdings": [updated]},
    )

    result[matching_index] = updated
    return result

def merge_liability_records(
    existing: list[dict[str, Any]],
    new_liability: dict[str, Any],
    *,
    operation: str = "create",
) -> list[dict[str, Any]]:
    """기존 대출 기록을 보존하면서 신규 등록 또는 수정을 수행한다."""

    if operation not in {"create", "update"}:
        raise ValueError("operation must be create or update")

    if not isinstance(existing, list):
        raise ValueError("Existing liabilities must be a list")

    if not isinstance(new_liability, dict):
        raise ValueError("Liability must be a dictionary")

    # 기존 대출 목록 검증
    validate_profile(
        "financial_profile",
        {"liabilities": existing},
    )

    liability_id = new_liability.get("liability_id")

    if not isinstance(liability_id, str) or not liability_id.strip():
        raise ValueError("Valid liability_id is required")

    result = deepcopy(existing)

    matching_index = next(
        (
            index
            for index, liability in enumerate(result)
            if liability["liability_id"] == liability_id
        ),
        None,
    )

    if operation == "create":
        if matching_index is not None:
            raise ValueError("Duplicate liability_id")

        validate_profile(
            "financial_profile",
            {"liabilities": [new_liability]},
        )

        result.append(deepcopy(new_liability))
        return result

    # update: 기존 대출만 수정
    if matching_index is None:
        raise ValueError("Unknown liability_id")

    updated = {
        **result[matching_index],
        **deepcopy(new_liability),
    }

    # 기존 대출의 유형은 임의 변경 금지
    if updated["liability_type"] != result[matching_index]["liability_type"]:
        raise ValueError("Cannot change liability_type")

    validate_profile(
        "financial_profile",
        {"liabilities": [updated]},
    )

    result[matching_index] = updated
    return result

def merge_policy_benefit_records(
    existing: list[dict[str, Any]],
    new_benefit: dict[str, Any],
    *,
    operation: str = "create",
) -> list[dict[str, Any]]:
    """기존 정책 수혜 이력을 보존하며 신규 등록 또는 수정한다."""

    if operation not in {"create", "update"}:
        raise ValueError("operation must be create or update")

    if not isinstance(existing, list):
        raise ValueError("Existing policy benefits must be a list")

    if not isinstance(new_benefit, dict):
        raise ValueError("Policy benefit must be a dictionary")

    validate_profile(
        "financial_profile",
        {"policy_benefits": existing},
    )

    enrollment_id = new_benefit.get("enrollment_id")

    if not isinstance(enrollment_id, str) or not enrollment_id.strip():
        raise ValueError("Valid enrollment_id is required")

    result = deepcopy(existing)

    matching_index = next(
        (
            index
            for index, benefit in enumerate(result)
            if benefit["enrollment_id"] == enrollment_id
        ),
        None,
    )

    if operation == "create":
        if matching_index is not None:
            raise ValueError("Duplicate enrollment_id")

        validate_profile(
            "financial_profile",
            {"policy_benefits": [new_benefit]},
        )

        result.append(deepcopy(new_benefit))
        return result

    # update: 기존 수혜 기록만 수정
    if matching_index is None:
        raise ValueError("Unknown enrollment_id")

    updated = {
        **result[matching_index],
        **deepcopy(new_benefit),
    }

    validate_profile(
        "financial_profile",
        {"policy_benefits": [updated]},
    )

    result[matching_index] = updated
    return result