import pytest

from agent.profile.numeric_uncertainty import (
    has_uncertain_numeric_expression,
)


# 1. Symbol-based ranges

@pytest.mark.parametrize(
    "text",
    [
        "월 소득은 250~300만원입니다.",
        "월 소득은 250～300만원입니다.",
        "월 소득은 250-300만원입니다.",
        "월 소득은 250–300만원입니다.",
        "월 소득은 250—300만원입니다.",
        "월 소득은 250만원 ~ 300만원입니다.",
        "나이는 25~30살입니다.",
        "가구원은 2~3명입니다.",
        "자산은 1억~2억원입니다.",
        "월 소득은 2,500,000~3,000,000원입니다.",
    ],
)
def test_symbol_based_range(text):
    assert has_uncertain_numeric_expression(text) is True


# 2. Natural-language ranges

@pytest.mark.parametrize(
    "text",
    [
        "월 소득은 250만원에서 300만원 사이입니다.",
        "월 소득은 250만원부터 300만원입니다.",
        "나이는 25살에서 30살 사이입니다.",
        "가구원은 2명에서 3명입니다.",
        "자산은 1억원부터 2억원 사이입니다.",
        "생활비는 80만원에서 100만원입니다.",
    ],
)
def test_natural_language_range(text):
    assert has_uncertain_numeric_expression(text) is True


# 3. Lower and upper bounds

@pytest.mark.parametrize(
    "text",
    [
        "월 소득은 300만원 이상입니다.",
        "월 소득은 300만원 이하입니다.",
        "월 소득은 300만원 초과입니다.",
        "월 소득은 300만원 미만입니다.",
        "나이는 25세 이상입니다.",
        "가구원은 3명 이하입니다.",
        "자산은 1억원 이상입니다.",
        "부채는 1000만원 미만입니다.",
    ],
)
def test_numeric_bounds(text):
    assert has_uncertain_numeric_expression(text) is True


# 4. Approximate suffixes

@pytest.mark.parametrize(
    "text",
    [
        "월 소득은 300만원 정도입니다.",
        "월 소득은 300만원 내외입니다.",
        "월 소득은 300만원가량입니다.",
        "월 소득은 300만원쯤 됩니다.",
        "월 소득은 300만원 전후입니다.",
        "월 소득은 300만원 안팎입니다.",
        "나이는 26살 정도입니다.",
        "가구원은 3명 정도입니다.",
        "자산은 1억원쯤 됩니다.",
        "생활비는 100만원가량입니다.",
    ],
)
def test_approximate_suffix(text):
    assert has_uncertain_numeric_expression(text) is True


# 5. Approximate prefixes

@pytest.mark.parametrize(
    "text",
    [
        "월 소득은 약 300만원입니다.",
        "월 소득은 대략 300만원입니다.",
        "월 소득은 대충 300만원입니다.",
        "월 소득은 얼추 300만원입니다.",
        "약 26살입니다.",
        "대략 3명입니다.",
        "자산은 약 1억원입니다.",
        "생활비는 대략 100만원입니다.",
    ],
)
def test_approximate_prefix(text):
    assert has_uncertain_numeric_expression(text) is True


# 6. Broad numeric bands

@pytest.mark.parametrize(
    "text",
    [
        "월 소득은 300만원대입니다.",
        "월 소득은 300만원대예요.",
        "월 소득은 300만원대에요.",
        "저는 20대입니다.",
        "저는 30대예요.",
        "자산은 1억원대입니다.",
        "생활비는 100만원대",
        "저는 20대이고 직장인입니다.",
    ],
)
def test_numeric_band(text):
    assert has_uncertain_numeric_expression(text) is True


# 7. Negative quantities

@pytest.mark.parametrize(
    "text",
    [
        "자산은 마이너스 100만원입니다.",
        "자산은 음수 100만원입니다.",
        "월 소득은 마이너스 300만원입니다.",
        "부채는 음수 1000만원입니다.",
    ],
)
def test_negative_quantity(text):
    assert has_uncertain_numeric_expression(text) is True


# 8. Exact numeric expressions

@pytest.mark.parametrize(
    "text",
    [
        "월 소득은 300만원입니다.",
        "세후 월급은 250만원입니다.",
        "세전 연봉은 4000만원입니다.",
        "저는 26살입니다.",
        "저는 26세입니다.",
        "가구원은 1명입니다.",
        "가구원은 2인입니다.",
        "부채는 0원입니다.",
        "자산은 1억원입니다.",
        "자산은 1억 5000만원입니다.",
        "월 소득은 250.5만원입니다.",
        "월 소득은 3,000,000원입니다.",
        "생활비는 100만원입니다.",
        "매달 50만원씩 저축합니다.",
        "저는 서울 마포구에 거주합니다.",
        "저는 직장인입니다.",
        "저는 집이 없습니다.",
        "안녕하세요.",
        "",
        "   ",
    ],
)
def test_exact_numeric_expression(text):
    assert has_uncertain_numeric_expression(text) is False


# 9. Mixed information

@pytest.mark.parametrize(
    "text",
    [
        "저는 26살이고 월 소득은 300만원 정도입니다.",
        "서울에 살고 월 소득은 250~300만원입니다.",
        "월 소득은 300만원이고 생활비는 약 100만원입니다.",
        "가구원은 1명이고 자산은 1억원대입니다.",
    ],
)
def test_mixed_information(text):
    assert has_uncertain_numeric_expression(text) is True


# 10. Invalid input types

@pytest.mark.parametrize(
    "text",
    [None, 300, True, [], {}],
)
def test_invalid_input_type(text):
    with pytest.raises(TypeError):
        has_uncertain_numeric_expression(text)


# 11. Known limitations

@pytest.mark.parametrize(
    "text",
    [
        "생년월일은 2000-03-15입니다.",
        "2001-12-25에 태어났고 월 소득은 300만원입니다.",
    ],
)
def test_iso_date_is_not_range(text):
    assert has_uncertain_numeric_expression(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "자산은 -100만원입니다.",
        "자산은 - 100만원입니다.",
    ],
)
def test_signed_negative_quantity(text):
    assert has_uncertain_numeric_expression(text) is True



# 12. ISO date and numeric safety regression

@pytest.mark.parametrize(
    "text",
    [
        "생년월일은 2000-02-29입니다.",
        "생년월일은 2000-03-15이고 월급은 300만원입니다.",
        "2000-03-15에 태어났고 부채는 0원입니다.",
    ],
)
def test_valid_date_with_exact_information(text):
    assert has_uncertain_numeric_expression(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "생년월일은 2000-13-15입니다.",
        "생년월일은 2001-02-29입니다.",
        "2000-03-15에 태어났고 월급은 250~300만원입니다.",
        "2000-03-15에 태어났고 자산은 -100만원입니다.",
        "2000-03-15에 태어났고 월급은 약 300만원입니다.",
        "자산은 −100만원입니다.",
        "자산은 －100만원입니다.",
    ],
)
def test_date_and_unsafe_numeric_information(text):
    assert has_uncertain_numeric_expression(text) is True
