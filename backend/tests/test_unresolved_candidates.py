from copy import deepcopy

import pytest

from agent.profile.extraction_validation import (
    validate_unresolved_candidate,
    validate_extraction_result,
)


USER_TEXT = "월급은 250만 원입니다."
TURN_ID = "turn_001"


@pytest.fixture
def candidate():
    return {
        "type": "income",
        "period": "monthly",
        "raw_amount": "250만 원",
        "amount_krw": 2500000,
        "tax_basis": "unknown",
        "quote": "월급은 250만 원",
        "method": "rule",
        "turn_id": TURN_ID,
        "reason": "unknown_tax_basis",
    }


def validate(candidate, text=USER_TEXT):
    validate_unresolved_candidate(
        candidate,
        user_text=text,
        turn_id=TURN_ID,
    )


def validate_result(result):
    validate_extraction_result(
        result,
        user_text=USER_TEXT,
        turn_id=TURN_ID,
    )


# 1. 정상적인 불명확 후보
def test_valid_candidate(candidate):
    validate(candidate)


# 2. 지원하지 않는 소득 유형
@pytest.mark.parametrize(
    "period, basis",
    [
        ("monthly", "gross"),
        ("annual", "net"),
    ],
)
def test_unsupported_income_type(candidate, period, basis):
    label = "월급" if period == "monthly" else "연봉"
    tax = "세전" if basis == "gross" else "세후"
    quote = f"{tax} {label} 250만 원"

    candidate.update({
        "period": period,
        "tax_basis": basis,
        "quote": quote,
        "reason": "unsupported_income_type",
    })

    validate(candidate, quote)


# 3. 세전·세후 충돌
def test_conflicting_tax_basis(candidate):
    candidate["reason"] = "conflicting_tax_basis"
    candidate["quote"] = "세전 월급은 세후 250만 원"

    validate(candidate, candidate["quote"])


# 4. 유효하지 않은 금액
def test_invalid_income_amount(candidate):
    candidate.update({
        "raw_amount": "2,50만 원",
        "amount_krw": None,
        "quote": "월급은 2,50만 원",
        "reason": "invalid_income_amount",
    })

    validate(candidate, candidate["quote"])


# 5. 필수 필드 누락
@pytest.mark.parametrize(
    "field",
    [
        "type",
        "period",
        "raw_amount",
        "amount_krw",
        "tax_basis",
        "quote",
        "method",
        "turn_id",
        "reason",
    ],
)
def test_missing_required_field(candidate, field):
    del candidate[field]

    with pytest.raises(ValueError):
        validate(candidate)


# 6. 허용하지 않는 분류 값
@pytest.mark.parametrize(
    "field, value",
    [
        ("type", "asset"),
        ("period", "weekly"),
        ("tax_basis", "estimated"),
        ("method", "manual"),
        ("reason", "unknown"),
    ],
)
def test_invalid_classification(candidate, field, value):
    candidate[field] = value

    with pytest.raises(ValueError):
        validate(candidate)


# 7. 원문에 없는 근거
def test_fabricated_quote(candidate):
    candidate["quote"] = "월급은 300만 원"

    with pytest.raises(ValueError):
        validate(candidate)


# 8. 원문 근거와 금액 표현 불일치
def test_raw_amount_not_in_quote(candidate):
    candidate["raw_amount"] = "300만 원"

    with pytest.raises(ValueError):
        validate(candidate)


# 9. 잘못된 발화 ID
def test_turn_id_mismatch(candidate):
    candidate["turn_id"] = "turn_002"

    with pytest.raises(ValueError):
        validate(candidate)


# 10. 금액과 원문 불일치
def test_amount_mismatch(candidate):
    candidate["amount_krw"] = 3000000

    with pytest.raises(ValueError):
        validate(candidate)


# 11. 잘못된 금액 자료형
@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        -2500000,
        2500000.0,
        "2500000",
    ],
)
def test_invalid_amount_type(candidate, value):
    candidate["amount_krw"] = value

    with pytest.raises(ValueError):
        validate(candidate)


# 12. 금액 누락
def test_missing_amount(candidate):
    candidate["amount_krw"] = None

    with pytest.raises(ValueError):
        validate(candidate)


# 13. 세전·세후 분류와 이유 불일치
@pytest.mark.parametrize("basis", ["net", "gross"])
def test_unknown_basis_inconsistency(candidate, basis):
    candidate["tax_basis"] = basis

    with pytest.raises(ValueError):
        validate(candidate)


# 14. 지원하는 소득 유형을 미지원으로 표시
@pytest.mark.parametrize(
    "period, basis",
    [
        ("monthly", "net"),
        ("annual", "gross"),
        ("monthly", "unknown"),
    ],
)
def test_unsupported_type_inconsistency(
    candidate, period, basis
):
    candidate.update({
        "period": period,
        "tax_basis": basis,
        "reason": "unsupported_income_type",
    })

    with pytest.raises(ValueError):
        validate(candidate)


# 15. 정상 금액을 유효하지 않은 금액으로 표시
def test_invalid_amount_reason_inconsistency(candidate):
    candidate["reason"] = "invalid_income_amount"

    with pytest.raises(ValueError):
        validate(candidate)


# 16. 허용하지 않는 추가 필드
def test_unexpected_field(candidate):
    candidate["target_field"] = (
        "financial_profile.monthly_net_income_krw"
    )

    with pytest.raises(ValueError):
        validate(candidate)


# 17. 정상적인 부분 완료 결과
def test_partial_result(candidate):
    validate_result({
        "status": "partial",
        "information": [],
        "unresolved_candidates": [candidate],
    })


# 18. 완료 또는 실패 결과에 불명확 후보 포함 금지
@pytest.mark.parametrize("status", ["completed", "failed"])
def test_invalid_result_status(candidate, status):
    with pytest.raises(ValueError):
        validate_result({
            "status": status,
            "information": [],
            "unresolved_candidates": [candidate],
        })


# 19. 기존 계약 호환성
@pytest.mark.parametrize(
    "status",
    ["completed", "partial", "failed"],
)
def test_legacy_result_compatibility(status):
    validate_result({
        "status": status,
        "information": [],
    })


# 20. 비어 있는 후보 목록 허용
@pytest.mark.parametrize(
    "status",
    ["completed", "partial", "failed"],
)
def test_empty_candidates(status):
    validate_result({
        "status": status,
        "information": [],
        "unresolved_candidates": [],
    })


# 21. 잘못된 후보 목록 자료형
@pytest.mark.parametrize(
    "value",
    [None, {}, "invalid", 123],
)
def test_invalid_candidate_list(value):
    with pytest.raises(ValueError):
        validate_result({
            "status": "partial",
            "information": [],
            "unresolved_candidates": value,
        })


# 22. 목록 내부의 잘못된 후보 검증
def test_invalid_nested_candidate(candidate):
    candidate["amount_krw"] = 999

    with pytest.raises(ValueError):
        validate_result({
            "status": "partial",
            "information": [],
            "unresolved_candidates": [candidate],
        })


# 23. 검증 과정에서 원본 데이터 변경 금지
def test_validation_does_not_mutate(candidate):
    original = deepcopy(candidate)

    validate(candidate)

    assert candidate == original