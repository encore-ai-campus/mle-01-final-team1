import pytest

from agent.profile.income_candidates import (
    extract_income_candidates,
)


NET_INCOME = "financial_profile.monthly_net_income_krw"
GROSS_INCOME = "financial_profile.annual_gross_income_krw"


# 1. 세후 월 소득 표현
@pytest.mark.parametrize(
    "text",
    [
        "세후 월급 250만 원",
        "월급은 세후 250만 원",
        "월급이 세후 250만 원",
        "세후 월 소득 250만 원",
        "월 소득은 세후 250만 원",
        "월 실수령액 250만 원",
        "월 실수령액은 250만 원",
        "세후 월 실수령액 250만 원",
    ],
)
def test_monthly_net_income(text):
    candidates = extract_income_candidates(text)

    assert len(candidates) == 1

    item = candidates[0]

    assert item["period"] == "monthly"
    assert item["tax_basis"] == "net"
    assert item["amount_krw"] == 2500000
    assert item["target_field"] == NET_INCOME
    assert item["status"] == "resolved"
    assert item["reason"] is None


# 2. 세전 연봉 표현
@pytest.mark.parametrize(
    "text",
    [
        "세전 연봉 4000만 원",
        "연봉은 세전 4000만 원",
        "연봉이 세전 4000만 원",
    ],
)
def test_annual_gross_income(text):
    item = extract_income_candidates(text)[0]

    assert item["period"] == "annual"
    assert item["tax_basis"] == "gross"
    assert item["amount_krw"] == 40000000
    assert item["target_field"] == GROSS_INCOME
    assert item["status"] == "resolved"


# 3. 다양한 금액 표현
@pytest.mark.parametrize(
    "text, expected",
    [
        ("세후 월급 250만원", 2500000),
        ("세후 월급 250.5만원", 2505000),
        ("세후 월급 2,500,000원", 2500000),
        ("세후 월급 2500000원", 2500000),
        ("세후 월급 0원", 0),
        ("세전 연봉 1억 5000만원", 150000000),
        ("세전 연봉 1억 5천만 원", 150000000),
        ("세전 연봉 1.5억원", 150000000),
    ],
)
def test_money_formats(text, expected):
    item = extract_income_candidates(text)[0]

    assert item["amount_krw"] == expected
    assert item["status"] == "resolved"


# 4. 세전·세후 불명확
@pytest.mark.parametrize(
    "text, period, amount",
    [
        ("월급은 250만 원", "monthly", 2500000),
        ("월 소득 300만 원", "monthly", 3000000),
        ("연봉은 4000만 원", "annual", 40000000),
    ],
)
def test_unknown_tax_basis(text, period, amount):
    item = extract_income_candidates(text)[0]

    assert item["period"] == period
    assert item["amount_krw"] == amount
    assert item["tax_basis"] == "unknown"
    assert item["target_field"] is None
    assert item["status"] == "unresolved"
    assert item["reason"] == "unknown_tax_basis"


# 5. 현재 DB에서 지원하지 않는 소득 유형
@pytest.mark.parametrize(
    "text, period, basis",
    [
        ("세전 월급 300만 원", "monthly", "gross"),
        ("월급은 세전 300만 원", "monthly", "gross"),
        ("세후 연봉 4000만 원", "annual", "net"),
        ("연봉은 세후 4000만 원", "annual", "net"),
    ],
)
def test_unsupported_income_type(text, period, basis):
    item = extract_income_candidates(text)[0]

    assert item["period"] == period
    assert item["tax_basis"] == basis
    assert item["amount_krw"] is not None
    assert item["target_field"] is None
    assert item["status"] == "unresolved"
    assert item["reason"] == "unsupported_income_type"


# 6. 세전·세후 표현 충돌
@pytest.mark.parametrize(
    "text",
    [
        "세전 월급은 세후 250만 원",
        "세후 연봉은 세전 4000만 원",
        "세전 월 실수령액 250만 원",
    ],
)
def test_conflicting_tax_basis(text):
    item = extract_income_candidates(text)[0]

    assert item["tax_basis"] == "unknown"
    assert item["target_field"] is None
    assert item["status"] == "unresolved"
    assert item["reason"] == "conflicting_tax_basis"


# 7. 동일한 세전·세후 표현 반복
@pytest.mark.parametrize(
    "text, field",
    [
        ("세후 월급은 세후 250만 원", NET_INCOME),
        ("세전 연봉은 세전 4000만 원", GROSS_INCOME),
    ],
)
def test_repeated_same_tax_basis(text, field):
    item = extract_income_candidates(text)[0]

    assert item["target_field"] == field
    assert item["status"] == "resolved"


# 8. 유효하지 않은 금액
@pytest.mark.parametrize(
    "text",
    [
        "세후 월급 2,50만 원",
        "세후 월급 1,00,000원",
        "세후 월급 0.1원",
        "세전 연봉 1000000000000001원",
    ],
)
def test_invalid_amount(text):
    item = extract_income_candidates(text)[0]

    assert item["amount_krw"] is None
    assert item["target_field"] is None
    assert item["status"] == "unresolved"
    assert item["reason"] == "invalid_income_amount"


# 9. 지원하지 않는 금액 표현
@pytest.mark.parametrize(
    "text",
    [
        "세후 월급 2백50만원",
        "세후 월급 3천5백만원",
        "세후 월급 -250만원",
        "세후 월급 250달러",
    ],
)
def test_unsupported_money_expression(text):
    assert extract_income_candidates(text) == []


# 10. 복수 소득 추출
def test_multiple_income_candidates():
    candidates = extract_income_candidates(
        "세후 월급은 250만 원이고 "
        "연봉은 세전 4000만 원입니다."
    )

    assert len(candidates) == 2
    assert candidates[0]["target_field"] == NET_INCOME
    assert candidates[1]["target_field"] == GROSS_INCOME


# 11. 명확한 후보와 불명확한 후보 보존
def test_resolved_and_unresolved_candidates():
    candidates = extract_income_candidates(
        "세후 월급은 250만 원이고 "
        "연봉은 4000만 원입니다."
    )

    assert len(candidates) == 2
    assert candidates[0]["status"] == "resolved"
    assert candidates[1]["status"] == "unresolved"


# 12. 동일 필드의 서로 다른 값 보존
def test_multiple_values_for_same_field():
    candidates = extract_income_candidates(
        "세후 월급은 250만 원이었는데 "
        "월급은 세후 300만 원으로 올랐어요."
    )

    assert len(candidates) == 2

    assert [
        item["amount_krw"]
        for item in candidates
    ] == [2500000, 3000000]


# 13. 원문 근거 보존
def test_original_quote_preserved():
    text = "저는 현재 월급이 세후 250.5만 원입니다."

    item = extract_income_candidates(text)[0]

    assert item["raw_text"] in text
    assert item["raw_amount"] in item["raw_text"]
    assert item["raw_amount"] == "250.5만 원"
    assert item["type"] == "income"


# 14. 소득 정보가 없는 입력
@pytest.mark.parametrize(
    "text",
    [
        "",
        "안녕하세요.",
        "적금 상품을 추천해 주세요.",
        "매달 50만 원씩 저축하고 싶어요.",
        "서울 마포구에 살고 있어요.",
    ],
)
def test_no_income_information(text):
    assert extract_income_candidates(text) == []


# 15. 문맥 판단과 소득 추출 분리
@pytest.mark.parametrize(
    "text",
    [
        "친구는 세후 월급이 250만 원이에요.",
        "세후 월급이 250만 원이라고 가정하면?",
        "세후 월급이 250만 원은 아니에요.",
        "예전에는 세후 월급이 250만 원이었어요.",
    ],
)
def test_context_not_classified(text):
    item = extract_income_candidates(text)[0]

    assert item["amount_krw"] == 2500000
    assert "subject" not in item
    assert "context" not in item
    assert "assertion" not in item