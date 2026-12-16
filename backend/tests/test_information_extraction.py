import pytest

from agent.profile.information_extraction import (
    extract_rule_information,
)
from agent.profile.extraction_validation import (
    validate_extraction_result,
)


TURN_ID = "turn_001"

NET_INCOME = "financial_profile.monthly_net_income_krw"
GROSS_INCOME = "financial_profile.annual_gross_income_krw"


def extract(text):
    return extract_rule_information(
        text,
        turn_id=TURN_ID,
    )


# 1. 세후 월급 추출
def test_monthly_net_income():
    result = extract("저는 세후 월급이 250만 원이에요.")

    assert result["status"] == "completed"
    assert len(result["information"]) == 1

    item = result["information"][0]

    assert item["field"] == NET_INCOME
    assert item["raw_value"] == 2500000


# 2. 세전 연봉 추출
def test_annual_gross_income():
    result = extract("세전 연봉은 4000만 원입니다.")

    assert result["status"] == "completed"

    item = result["information"][0]

    assert item["field"] == GROSS_INCOME
    assert item["raw_value"] == 40000000


# 3. 월 실수령액 추출
def test_monthly_take_home_income():
    result = extract("월 실수령액은 250만 원입니다.")

    item = result["information"][0]

    assert item["field"] == NET_INCOME
    assert item["raw_value"] == 2500000


# 4. 금액 표현 처리
@pytest.mark.parametrize(
    "text, expected",
    [
        ("세후 월급 250만원", 2500000),
        ("세후 월급 2,500,000원", 2500000),
        ("세후 월급 2500000원", 2500000),
        ("세후 월급 0원", 0),
    ],
)
def test_income_amount_formats(text, expected):
    result = extract(text)

    assert result["information"][0]["raw_value"] == expected


# 5. 세전·세후가 불명확한 소득
@pytest.mark.parametrize(
    "text",
    [
        "월급은 250만 원입니다.",
        "연봉은 4000만 원입니다.",
        "월 소득은 300만 원입니다.",
    ],
)
def test_unknown_income_basis(text):
    result = extract(text)

    assert result["status"] == "partial"
    assert result["information"] == []
    assert result["reason"] == "unresolved_income_information"


# 6. 지원하지 않는 소득 유형
@pytest.mark.parametrize(
    "text",
    [
        "세전 월급은 300만 원입니다.",
        "세후 연봉은 4000만 원입니다.",
    ],
)
def test_unsupported_income_type(text):
    result = extract(text)

    assert result["status"] == "partial"
    assert result["information"] == []


# 7. 복수 소득 정보 추출
def test_multiple_income_information():
    result = extract(
        "세후 월급은 250만 원이고 "
        "세전 연봉은 4000만 원입니다."
    )

    assert result["status"] == "completed"
    assert len(result["information"]) == 2

    values = {
        item["field"]: item["raw_value"]
        for item in result["information"]
    }

    assert values[NET_INCOME] == 2500000
    assert values[GROSS_INCOME] == 40000000


# 8. 명확한 정보와 불명확한 정보가 함께 존재
def test_partial_income_extraction():
    result = extract(
        "세후 월급은 250만 원이고 "
        "연봉은 4000만 원입니다."
    )

    assert result["status"] == "partial"
    assert len(result["information"]) == 1
    assert result["information"][0]["field"] == NET_INCOME


# 9. 정보의 의미를 임의로 확정하지 않는다.
@pytest.mark.parametrize(
    "text",
    [
        "저는 세후 월급이 250만 원입니다.",
        "친구는 세후 월급이 250만 원입니다.",
        "세후 월급이 250만 원이라고 가정하면?",
        "세후 월급이 250만 원은 아닙니다.",
        "세후 월급이 250만 원이면 충분할까요?",
    ],
)
def test_semantic_classification_not_assumed(text):
    result = extract(text)

    item = result["information"][0]

    assert item["subject"] == "unknown"
    assert item["context"] == "unknown"
    assert item["assertion"] == "unknown"
    assert "scope" not in item


# 10. 추출 방식 기록
def test_extraction_method():
    result = extract("세후 월급 250만 원")

    assert result["information"][0]["method"] == "rule"


# 11. 현재 발화 ID 기록
def test_turn_id():
    result = extract("세후 월급 250만 원")

    assert result["information"][0]["turn_id"] == TURN_ID


# 12. 추출 근거가 실제 원문에 존재
def test_quote_exists_in_original_text():
    text = "저는 현재 세후 월급이 250만 원이에요."

    result = extract(text)

    assert result["information"][0]["quote"] in text


# 13. 소득 정보가 없는 일반 입력
@pytest.mark.parametrize(
    "text",
    [
        "안녕하세요.",
        "적금 상품을 추천해 주세요.",
        "청년 주거 정책을 알려주세요.",
        "매달 50만 원씩 저축하고 싶어요.",
    ],
)
def test_no_income_information(text):
    result = extract(text)

    assert result["status"] == "completed"
    assert result["information"] == []


# 14. 신규 추출 계약 충족
def test_extraction_result_contract():
    text = "세후 월급 250만 원"

    result = extract(text)

    validate_extraction_result(
        result,
        user_text=text,
        turn_id=TURN_ID,
    )


# 15. 잘못된 사용자 입력 거부
@pytest.mark.parametrize("text", ["", "   "])
def test_invalid_user_text(text):
    with pytest.raises(ValueError):
        extract(text)


# 16. 잘못된 발화 ID 거부
@pytest.mark.parametrize("turn_id", [None, "", "   "])
def test_invalid_turn_id(turn_id):
    with pytest.raises(ValueError):
        extract_rule_information(
            "세후 월급 250만 원",
            turn_id=turn_id,
        )


# 17. 동일 필드의 서로 다른 추출 값 보존
def test_conflicting_income_values_preserved():
    result = extract(
        "세후 월급은 250만 원이었는데 "
        "세후 월급은 300만 원으로 올랐어요."
    )

    assert len(result["information"]) == 2

    values = [
        item["raw_value"]
        for item in result["information"]
    ]

    assert values == [2500000, 3000000]

# 18. 개선된 소득 표현 지원
@pytest.mark.parametrize(
    "text, field, expected",
    [
        ("월급은 세후 250만 원", NET_INCOME, 2500000),
        ("연봉은 세전 4000만 원", GROSS_INCOME, 40000000),
        ("세후 월급 250.5만 원", NET_INCOME, 2505000),
        ("세전 연봉 1억 5000만 원", GROSS_INCOME, 150000000),
    ],
)
def test_improved_income_extraction(text, field, expected):
    result = extract(text)

    assert result["status"] == "completed"
    assert len(result["information"]) == 1
    assert result["information"][0]["field"] == field
    assert result["information"][0]["raw_value"] == expected
    assert result["unresolved_candidates"] == []


# 19. 불명확한 소득 후보 보존
@pytest.mark.parametrize(
    "text, period, basis, amount, reason",
    [
        (
            "월급은 250만 원",
            "monthly", "unknown", 2500000,
            "unknown_tax_basis",
        ),
        (
            "연봉은 4000만 원",
            "annual", "unknown", 40000000,
            "unknown_tax_basis",
        ),
        (
            "세전 월급 300만 원",
            "monthly", "gross", 3000000,
            "unsupported_income_type",
        ),
        (
            "세후 연봉 4000만 원",
            "annual", "net", 40000000,
            "unsupported_income_type",
        ),
        (
            "세전 월급은 세후 250만 원",
            "monthly", "unknown", 2500000,
            "conflicting_tax_basis",
        ),
        (
            "세후 월급 2,50만 원",
            "monthly", "net", None,
            "invalid_income_amount",
        ),
    ],
)
def test_unresolved_income_preserved(
    text, period, basis, amount, reason
):
    result = extract(text)

    assert result["status"] == "partial"
    assert result["information"] == []
    assert len(result["unresolved_candidates"]) == 1

    candidate = result["unresolved_candidates"][0]

    assert candidate["period"] == period
    assert candidate["tax_basis"] == basis
    assert candidate["amount_krw"] == amount
    assert candidate["reason"] == reason
    assert candidate["method"] == "rule"
    assert candidate["turn_id"] == TURN_ID
    assert candidate["quote"] in text


# 20. 확정 필드와 불명확한 후보 동시 보존
def test_resolved_and_unresolved_preserved():
    result = extract(
        "세후 월급은 250만 원이고 "
        "연봉은 4000만 원입니다."
    )

    assert result["status"] == "partial"
    assert len(result["information"]) == 1
    assert len(result["unresolved_candidates"]) == 1

    assert result["information"][0]["field"] == NET_INCOME
    assert result["information"][0]["raw_value"] == 2500000

    candidate = result["unresolved_candidates"][0]

    assert candidate["amount_krw"] == 40000000
    assert candidate["reason"] == "unknown_tax_basis"


# 21. 복수 불명확 후보 보존
def test_multiple_unresolved_candidates():
    result = extract(
        "월급은 250만 원이고 "
        "연봉은 4000만 원입니다."
    )

    assert result["status"] == "partial"
    assert result["information"] == []

    candidates = result["unresolved_candidates"]

    assert len(candidates) == 2
    assert candidates[0]["amount_krw"] == 2500000
    assert candidates[1]["amount_krw"] == 40000000


# 22. 정보가 없는 경우 빈 후보 목록 반환
def test_empty_unresolved_candidates():
    result = extract("안녕하세요.")

    assert result["status"] == "completed"
    assert result["information"] == []
    assert result["unresolved_candidates"] == []


# 23. 확장된 공통 계약 충족
def test_extended_extraction_contract():
    text = (
        "월급은 세후 250만 원이고 "
        "연봉은 4000만 원입니다."
    )

    result = extract(text)

    validate_extraction_result(
        result,
        user_text=text,
        turn_id=TURN_ID,
    )


# 24. 실제 소득과 가상 소득을 임의로 병합하지 않는다.
def test_actual_and_hypothetical_income_preserved():
    result = extract(
        "현재 세후 월급은 250만 원인데 "
        "세후 월급이 300만 원이라고 가정하면?"
    )

    assert len(result["information"]) == 2

    assert [
        item["raw_value"]
        for item in result["information"]
    ] == [2500000, 3000000]

    for item in result["information"]:
        assert item["context"] == "unknown"
        assert item["subject"] == "unknown"
        assert item["assertion"] == "unknown"

# 기본·소득·금융 프로필 통합 추출 테스트

def test_integrated_profile_extraction():
    text = (
        "저는 서울 마포구에 살아요. "
        "26살이고 직장인입니다. "
        "세후 월급은 250만원입니다. "
        "월 생활비는 100만원입니다. "
        "매달 50만원씩 저축할 수 있어요."
    )

    result = extract_rule_information(
        text,
        turn_id="turn-1",
    )

    values = {
        item["field"]: item["raw_value"]
        for item in result["information"]
    }

    assert result["status"] == "completed"
    assert len(result["information"]) == 7
    assert values == {
        "basic_profile.region_sido": "서울",
        "basic_profile.region_sigungu": "마포구",
        "age": 26,
        "basic_profile.employment_status": "employed",
        "financial_profile.monthly_net_income_krw": 2500000,
        "financial_profile.monthly_living_expenses_krw": 1000000,
        "financial_profile.reported_monthly_savings_capacity_krw": 500000,
    }


def test_integrated_extraction_with_unresolved_income():
    text = (
        "26살입니다. "
        "월급은 250만원입니다. "
        "월 생활비는 100만원입니다."
    )

    result = extract_rule_information(
        text,
        turn_id="turn-2",
    )

    assert result["status"] == "partial"

    values = {
        item["field"]: item["raw_value"]
        for item in result["information"]
    }

    assert values == {
        "age": 26,
        "financial_profile.monthly_living_expenses_krw": 1000000,
    }

    assert len(result["unresolved_candidates"]) == 1

    candidate = result["unresolved_candidates"][0]

    assert candidate["amount_krw"] == 2500000
    assert candidate["reason"] == "unknown_tax_basis"


def test_integrated_extraction_preserves_unknown_context():
    text = (
        "26살입니다. "
        "세후 월급은 250만원입니다. "
        "월 생활비는 100만원입니다."
    )

    result = extract_rule_information(
        text,
        turn_id="turn-3",
    )

    assert len(result["information"]) == 3

    for item in result["information"]:
        assert item["method"] == "rule"
        assert item["subject"] == "unknown"
        assert item["context"] == "unknown"
        assert item["assertion"] == "unknown"
        assert item["turn_id"] == "turn-3"
        assert item["quote"] in text


def test_integrated_extraction_preserves_multiple_candidates():
    text = (
        "저는 26살이고 친구는 28살이에요. "
        "제 월 생활비는 100만원입니다. "
        "친구의 월 생활비는 80만원입니다."
    )

    result = extract_rule_information(
        text,
        turn_id="turn-4",
    )

    ages = [
        item["raw_value"]
        for item in result["information"]
        if item["field"] == "age"
    ]

    expenses = [
        item["raw_value"]
        for item in result["information"]
        if item["field"]
        == "financial_profile.monthly_living_expenses_krw"
    ]

    assert ages == [26, 28]
    assert expenses == [1000000, 800000]


def test_integrated_extraction_does_not_infer_profile():
    text = (
        "매달 50만원씩 저축하고 싶어요. "
        "24개월 동안 저축할 계획입니다. "
        "현재 모아둔 돈은 300만원이에요."
    )

    result = extract_rule_information(
        text,
        turn_id="turn-5",
    )

    assert result["status"] == "completed"
    assert result["information"] == []
    assert result["unresolved_candidates"] == []