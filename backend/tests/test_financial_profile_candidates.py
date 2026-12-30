import pytest

from agent.profile.financial_profile_candidates import (
    extract_financial_profile_candidates,
)


LIVING = "financial_profile.monthly_living_expenses_krw"
SAVINGS = "financial_profile.reported_monthly_savings_capacity_krw"
TOTAL_ASSETS = "financial_profile.total_assets_krw"
AVAILABLE_ASSETS = "financial_profile.available_assets_krw"
TOTAL_DEBT = "financial_profile.total_debt_krw"
DEBT_PAYMENT = "financial_profile.monthly_debt_payment_krw"


def values(text, field):
    return [
        item["raw_value"]
        for item in extract_financial_profile_candidates(text)
        if item["field"] == field
    ]


# 1. 월 생활비 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("월 생활비는 100만 원이에요.", 1000000),
        ("한 달 생활비는 80만원입니다.", 800000),
        ("월 생활비가 120.5만원이에요.", 1205000),
        ("월 생활비는 1,500,000원입니다.", 1500000),
        ("월 생활비는 0원입니다.", 0),
    ],
)
def test_living_expenses(text, expected):
    assert values(text, LIVING) == [expected]


# 2. 월 저축 가능액 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("월 저축 가능액은 50만원입니다.", 500000),
        ("월 저축 가능 금액은 40만원입니다.", 400000),
        ("매달 50만 원씩 저축할 수 있어요.", 500000),
        ("매월 30만원을 저축할 수 있습니다.", 300000),
        ("월 20만원 정도 저축할 수 있어요.", 200000),
        ("월 저축 가능액은 0원입니다.", 0),
    ],
)
def test_savings_capacity(text, expected):
    assert values(text, SAVINGS) == [expected]


# 3. 총자산 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("총자산은 5000만원입니다.", 50000000),
        ("총 자산은 1억 5000만원입니다.", 150000000),
        ("총자산은 1억원입니다.", 100000000),
        ("총자산은 3,000,000원입니다.", 3000000),
        ("총자산은 0원입니다.", 0),
    ],
)
def test_total_assets(text, expected):
    assert values(text, TOTAL_ASSETS) == [expected]


# 4. 가용 자산 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("가용 자산은 500만원입니다.", 5000000),
        ("가용자산은 300만원이에요.", 3000000),
        ("당장 사용할 수 있는 돈은 200만원이에요.", 2000000),
        ("가용 자산은 50.5만원입니다.", 505000),
        ("가용 자산은 0원입니다.", 0),
    ],
)
def test_available_assets(text, expected):
    assert values(text, AVAILABLE_ASSETS) == [expected]


def test_available_assets_accepts_user_facing_synonym():
    assert values("사용 가능 자산은 500만 원이야.", AVAILABLE_ASSETS) == [5000000]
    assert values("사용 가능한 자산은 500만 원이야.", AVAILABLE_ASSETS) == [5000000]


# 5. 총부채 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("총부채는 2000만원입니다.", 20000000),
        ("전체 부채는 500만원입니다.", 5000000),
        ("전체 빚은 300만원입니다.", 3000000),
        ("총부채는 1억원입니다.", 100000000),
        ("총부채는 0원입니다.", 0),
    ],
)
def test_total_debt(text, expected):
    assert values(text, TOTAL_DEBT) == [expected]


# 6. 월 부채 상환액 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("월 부채 상환액은 30만원입니다.", 300000),
        ("월 대출 상환액은 50만원입니다.", 500000),
        ("매달 대출 상환에 30만원씩 내고 있어요.", 300000),
        ("매월 부채 상환에 20만원을 내고 있습니다.", 200000),
        ("월 부채 상환액은 0원입니다.", 0),
    ],
)
def test_debt_payment(text, expected):
    assert values(text, DEBT_PAYMENT) == [expected]


# 7. 상담 계획을 저축 가능액으로 추론하지 않는다.
@pytest.mark.parametrize(
    "text",
    [
        "매달 50만원씩 저축하고 싶어요.",
        "매달 50만원씩 저축하려고 해요.",
        "매달 50만원씩 저축할 계획입니다.",
        "매달 50만원씩 저축하고 있어요.",
        "24개월 동안 50만원씩 저축하려고 합니다.",
    ],
)
def test_no_inferred_savings_capacity(text):
    assert values(text, SAVINGS) == []


# 8. 불명확한 자산 유형을 임의로 분류하지 않는다.
@pytest.mark.parametrize(
    "text",
    [
        "현재 모아둔 돈은 300만원이에요.",
        "통장에 500만원이 있어요.",
        "저축한 돈은 1000만원입니다.",
        "목표 금액은 3000만원입니다.",
    ],
)
def test_ambiguous_assets(text):
    assert values(text, TOTAL_ASSETS) == []
    assert values(text, AVAILABLE_ASSETS) == []


# 9. 총자산과 가용 자산을 구분한다.
def test_asset_fields_are_separate():
    text = "총자산은 5000만원입니다."

    assert values(text, TOTAL_ASSETS) == [50000000]
    assert values(text, AVAILABLE_ASSETS) == []


# 10. 총부채로 월 상환액을 추론하지 않는다.
def test_no_inferred_debt_payment():
    text = "총부채는 0원입니다."

    assert values(text, TOTAL_DEBT) == [0]
    assert values(text, DEBT_PAYMENT) == []


# 11. 잘못된 금액은 제외한다.
@pytest.mark.parametrize(
    "text",
    [
        "월 생활비는 1,00만원입니다.",
        "총자산은 2,50만원입니다.",
        "총부채는 3,00만원입니다.",
    ],
)
def test_invalid_amount(text):
    assert extract_financial_profile_candidates(text) == []


# 12. 복수 후보를 보존한다.
def test_multiple_candidates():
    text = (
        "제 월 생활비는 100만원입니다. "
        "친구의 월 생활비는 80만원입니다."
    )

    assert values(text, LIVING) == [1000000, 800000]


# 13. 복합 금융 프로필 추출
def test_multiple_financial_fields():
    text = (
        "월 생활비는 100만원입니다. "
        "매달 50만원씩 저축할 수 있어요. "
        "총자산은 5000만원입니다. "
        "가용 자산은 300만원입니다. "
        "총부채는 1000만원입니다. "
        "월 대출 상환액은 30만원입니다."
    )

    assert values(text, LIVING) == [1000000]
    assert values(text, SAVINGS) == [500000]
    assert values(text, TOTAL_ASSETS) == [50000000]
    assert values(text, AVAILABLE_ASSETS) == [3000000]
    assert values(text, TOTAL_DEBT) == [10000000]
    assert values(text, DEBT_PAYMENT) == [300000]


# 14. 원문 근거 및 데이터 구조 검증
def test_original_quotes_and_structure():
    text = (
        "월 생활비는 100만원입니다. "
        "총자산은 5000만원입니다."
    )

    result = extract_financial_profile_candidates(text)

    assert len(result) == 2

    for item in result:
        assert set(item) == {
            "field",
            "raw_value",
            "quote",
        }
        assert item["quote"]
        assert item["quote"] in text
        assert type(item["raw_value"]) is int


# 15. 기존 프로필 스키마와 호환되는지 검증
def test_schema_compatibility():
    from agent.supervisor.tools.profile_fields import (
        validate_profile,
    )

    for field in (
        LIVING,
        SAVINGS,
        TOTAL_ASSETS,
        AVAILABLE_ASSETS,
        TOTAL_DEBT,
        DEBT_PAYMENT,
    ):
        validate_profile(
            "financial_profile",
            {field.split(".")[-1]: 500000},
        )


# 16. 금융 프로필 정보가 없는 입력
@pytest.mark.parametrize(
    "text",
    [
        "",
        "안녕하세요.",
        "적금 추천해 주세요.",
        "저는 26살입니다.",
        "세후 월급은 250만원입니다.",
    ],
)
def test_no_financial_information(text):
    assert extract_financial_profile_candidates(text) == []
