from copy import deepcopy

import pytest

from agent.profile.evidence_validation import (
    verify_information_evidence,
    verify_normalized_information,
    quote_positions,
)


TURN_ID = "turn-001"


def make_information(field, value, quote, **overrides):
    result = {
        "field": field,
        "status": "extracted",
        "value": value,
        "quote": quote,
        "method": "rule",
        "subject": "self",
        "context": "actual",
        "assertion": "statement",
        "turn_id": TURN_ID,
    }

    result.update(overrides)
    return result


def verify(text, field, value, quote, **overrides):
    return verify_information_evidence(
        make_information(
            field, value, quote, **overrides
        ),
        user_text=text,
        turn_id=TURN_ID,
    )


# 1. Valid evidence

@pytest.mark.parametrize(
    "text,field,value,quote",
    [
        (
            "저는 26살입니다.",
            "basic_profile.age", 26, "26살",
        ),
        (
            "저는 1인 가구입니다.",
            "basic_profile.household_size",
            1, "1인 가구입니다",
        ),
        (
            "2000년 3월 15일생입니다.",
            "basic_profile.birth_date",
            "2000-03-15", "2000년 3월 15일",
        ),
        (
            "저는 직장인입니다.",
            "basic_profile.employment_status",
            "employed", "직장인입니다",
        ),
        (
            "저는 무주택자입니다.",
            "basic_profile.owns_home",
            False, "무주택자입니다",
        ),
        (
            "정기적인 소득이 있어요.",
            "basic_profile.has_regular_income",
            True, "정기적인 소득이 있어요",
        ),
        (
            "정기적인 소득이 없어요.",
            "basic_profile.has_regular_income",
            False, "정기적인 소득이 없어요",
        ),
        (
            "저는 미혼입니다.",
            "basic_profile.marital_status",
            "single", "미혼입니다",
        ),
        (
            "저는 기혼입니다.",
            "basic_profile.marital_status",
            "married", "기혼입니다",
        ),
        (
            "세후 월급은 250만원입니다.",
            "financial_profile.monthly_net_income_krw",
            2500000, "250만원",
        ),
        (
            "월 실수령액은 250만원입니다.",
            "financial_profile.monthly_net_income_krw",
            2500000, "250만원",
        ),
        (
            "세전 연봉은 3600만원입니다.",
            "financial_profile.annual_gross_income_krw",
            36000000, "3600만원",
        ),
        (
            "월 생활비는 100만원입니다.",
            "financial_profile.monthly_living_expenses_krw",
            1000000, "100만원",
        ),
        (
            "매달 50만원씩 저축할 수 있어요.",
            "financial_profile.reported_monthly_savings_capacity_krw",
            500000, "50만원",
        ),
        (
            "총자산은 1억 5000만원입니다.",
            "financial_profile.total_assets_krw",
            150000000, "1억 5000만원",
        ),
        (
            "가용 자산은 300만원입니다.",
            "financial_profile.available_assets_krw",
            3000000, "300만원",
        ),
        (
            "총부채는 0원입니다.",
            "financial_profile.total_debt_krw",
            0, "0원",
        ),
        (
            "월 대출 상환액은 30만원입니다.",
            "financial_profile.monthly_debt_payment_krw",
            300000, "30만원",
        ),
    ],
)
def test_verified_evidence(text, field, value, quote):
    result = verify(text, field, value, quote)

    assert result["status"] == "verified"
    assert result["reason"] == "rule_evidence_matched"


# 2. Value mismatch

@pytest.mark.parametrize(
    "text,field,value,quote",
    [
        (
            "저는 26살입니다.",
            "basic_profile.age", 28, "26살",
        ),
        (
            "저는 1인 가구입니다.",
            "basic_profile.household_size",
            2, "1인 가구입니다",
        ),
        (
            "저는 직장인입니다.",
            "basic_profile.employment_status",
            "student", "직장인입니다",
        ),
        (
            "저는 무주택자입니다.",
            "basic_profile.owns_home",
            True, "무주택자입니다",
        ),
        (
            "월 생활비는 100만원입니다.",
            "financial_profile.monthly_living_expenses_krw",
            1500000, "100만원",
        ),
        (
            "세후 월급은 250만원입니다.",
            "financial_profile.monthly_net_income_krw",
            3000000, "250만원",
        ),
    ],
)
def test_evidence_mismatch(text, field, value, quote):
    result = verify(text, field, value, quote)

    assert result["status"] == "mismatch"
    assert result["reason"] == "evidence_value_mismatch"


# 3. Ambiguous numeric expressions

@pytest.mark.parametrize(
    "text,field,value,quote",
    [
        (
            "저는 25~30살입니다.",
            "basic_profile.age", 30, "30살",
        ),
        (
            "저는 26세 이상입니다.",
            "basic_profile.age", 26, "26세",
        ),
        (
            "월 생활비는 100만원 이하입니다.",
            "financial_profile.monthly_living_expenses_krw",
            1000000, "100만원",
        ),
        (
            "월 생활비는 100만원 정도입니다.",
            "financial_profile.monthly_living_expenses_krw",
            1000000, "100만원",
        ),
        (
            "총자산은 약 300만원입니다.",
            "financial_profile.total_assets_krw",
            3000000, "300만원",
        ),
        (
            "세후 월급은 250만원 내외입니다.",
            "financial_profile.monthly_net_income_krw",
            2500000, "250만원",
        ),
    ],
)
def test_ambiguous_evidence(text, field, value, quote):
    result = verify(text, field, value, quote)

    assert result["status"] == "ambiguous"
    assert result["reason"] == "uncertain_numeric_expression"


# 4. Insufficient or unrelated evidence

@pytest.mark.parametrize(
    "text,field,value,quote",
    [
        (
            "월급은 250만원입니다.",
            "financial_profile.monthly_net_income_krw",
            2500000, "250만원",
        ),
        (
            "세전 월급은 250만원입니다.",
            "financial_profile.monthly_net_income_krw",
            2500000, "250만원",
        ),
        (
            "세후 연봉은 3600만원입니다.",
            "financial_profile.annual_gross_income_krw",
            36000000, "3600만원",
        ),
        (
            "매달 50만원씩 저축하고 싶어요.",
            "financial_profile.reported_monthly_savings_capacity_krw",
            500000, "50만원",
        ),
        (
            "모아둔 돈은 300만원입니다.",
            "financial_profile.total_assets_krw",
            3000000, "300만원",
        ),
        (
            "총부채는 0원입니다.",
            "financial_profile.monthly_debt_payment_krw",
            0, "0원",
        ),
        (
            "저는 스물여섯 살입니다.",
            "basic_profile.age",
            26, "스물여섯 살",
        ),
        (
            "월 생활비는 100만원입니다.",
            "financial_profile.monthly_net_income_krw",
            1000000, "100만원",
        ),
    ],
)
def test_unverified_evidence(text, field, value, quote):
    result = verify(text, field, value, quote)

    assert result["status"] == "unverified"
    assert result["reason"] == "no_matching_rule_evidence"


# 5. Numeric boundaries

@pytest.mark.parametrize(
    "text,field,value,quote",
    [
        (
            "저는 126살입니다.",
            "basic_profile.age", 26, "26살",
        ),
        (
            "저는 -26살입니다.",
            "basic_profile.age", 26, "26살",
        ),
        (
            "저는 25.6살입니다.",
            "basic_profile.age", 6, "6살",
        ),
        (
            "월 생활비는 700만원입니다.",
            "financial_profile.monthly_living_expenses_krw",
            0, "00만원",
        ),
    ],
)
def test_unsafe_numeric_boundary(text, field, value, quote):
    result = verify(text, field, value, quote)

    assert result["status"] == "unverified"
    assert result["reason"] == "unsafe_numeric_boundary"


# 6. Repeated and unrelated quotes

def test_repeated_quote():
    result = verify(
        "저는 26살이고 친구도 26살입니다.",
        "basic_profile.age", 26, "26살",
    )

    assert result["status"] == "unverified"
    assert result["reason"] == "non_unique_quote"


def test_multiple_values_in_one_quote():
    text = "저는 26살이고 친구는 28살입니다."

    result = verify(
        text, "basic_profile.age", 26, text,
    )

    assert result["status"] == "ambiguous"
    assert result["reason"] == "multiple_evidence_values"


def test_unrelated_quote():
    result = verify(
        "월 생활비는 100만원이고 총자산은 300만원입니다.",
        "financial_profile.monthly_living_expenses_krw",
        1000000, "300만원",
    )

    assert result["status"] == "unverified"


# 7. Evidence is independent of storage eligibility

@pytest.mark.parametrize(
    "overrides",
    [
        {"subject": "other"},
        {"context": "hypothetical"},
        {"context": "consultation"},
        {"assertion": "question"},
        {"assertion": "negation"},
        {"assertion": "correction"},
        {"method": "llm"},
    ],
)
def test_classification_does_not_change_evidence(overrides):
    result = verify(
        "26살입니다.",
        "basic_profile.age", 26, "26살",
        **overrides,
    )

    assert result["status"] == "verified"


# 8. Unsuccessful normalization

@pytest.mark.parametrize(
    "status",
    ["invalid", "ambiguous", "conflict"],
)
def test_skip_unresolved_information(status):
    information = make_information(
        "basic_profile.age", 26, "26살",
        status=status,
        reason="unresolved_value",
    )

    information.pop("value")

    result = verify_information_evidence(
        information,
        user_text="26살입니다.",
        turn_id=TURN_ID,
    )

    assert result["status"] == "skipped"
    assert result["reason"] == "normalization_not_completed"


# 9. Batch verification and input preservation

def test_batch_verification():
    information = [
        make_information(
            "basic_profile.age", 26, "26살",
        ),
        make_information(
            "basic_profile.age", 28, "28살",
            subject="other",
        ),
    ]

    results = verify_normalized_information(
        information,
        user_text="저는 26살이고 친구는 28살입니다.",
        turn_id=TURN_ID,
    )

    assert len(results) == 2
    assert all(
        item["status"] == "verified"
        for item in results
    )


def test_empty_batch():
    assert verify_normalized_information(
        [],
        user_text="안녕하세요.",
        turn_id=TURN_ID,
    ) == []


def test_original_not_modified():
    information = make_information(
        "basic_profile.age", 26, "26살",
    )

    original = deepcopy(information)

    verify_information_evidence(
        information,
        user_text="26살입니다.",
        turn_id=TURN_ID,
    )

    assert information == original


@pytest.mark.parametrize(
    "text,quote,expected",
    [
        ("abc", "b", [1]),
        ("abcabc", "abc", [0, 3]),
        ("aaaa", "aa", [0, 1, 2]),
        ("abc", "z", []),
    ],
)
def test_quote_positions(text, quote, expected):
    assert quote_positions(text, quote) == expected


def test_invalid_quote_rejected():
    with pytest.raises(ValueError):
        verify(
            "저는 26살입니다.",
            "basic_profile.age", 28, "28살",
        )


def test_wrong_turn_rejected():
    with pytest.raises(ValueError):
        verify(
            "저는 26살입니다.",
            "basic_profile.age", 26, "26살",
            turn_id="wrong-turn",
        )


# Extended numeric uncertainty integration tests

@pytest.mark.parametrize(
    "text,field,value,quote",
    [
        (
            "세후 월급은 250-300만원입니다.",
            "financial_profile.monthly_net_income_krw",
            3000000, "300만원",
        ),
        (
            "세후 월급은 300만원쯤 됩니다.",
            "financial_profile.monthly_net_income_krw",
            3000000, "300만원",
        ),
        (
            "세후 월급은 300만원대입니다.",
            "financial_profile.monthly_net_income_krw",
            3000000, "300만원",
        ),
        (
            "세후 월급은 300만원 전후입니다.",
            "financial_profile.monthly_net_income_krw",
            3000000, "300만원",
        ),
        (
            "월 생활비는 80만원에서 100만원 사이입니다.",
            "financial_profile.monthly_living_expenses_krw",
            800000, "80만원",
        ),
        (
            "총자산은 - 100만원입니다.",
            "financial_profile.total_assets_krw",
            1000000, "100만원",
        ),
        (
            "총자산은 마이너스 100만원입니다.",
            "financial_profile.total_assets_krw",
            1000000, "100만원",
        ),
        (
            "2000-03-15에 태어났고 세후 월급은 약 300만원입니다.",
            "financial_profile.monthly_net_income_krw",
            3000000, "300만원",
        ),
    ],
)
def test_extended_numeric_uncertainty(text, field, value, quote):
    result = verify(text, field, value, quote)

    assert result["status"] != "verified"


@pytest.mark.parametrize(
    "text,field,value,quote",
    [
        (
            "2000-03-15에 태어났고 세후 월급은 300만원입니다.",
            "financial_profile.monthly_net_income_krw",
            3000000, "300만원",
        ),
        (
            "2000-02-29에 태어났고 총부채는 0원입니다.",
            "financial_profile.total_debt_krw",
            0, "0원",
        ),
        (
            "총자산은 1억 5000만원입니다.",
            "financial_profile.total_assets_krw",
            150000000, "1억 5000만원",
        ),
        (
            "세후 월급은 3,000,000원입니다.",
            "financial_profile.monthly_net_income_krw",
            3000000, "3,000,000원",
        ),
    ],
)
def test_extended_exact_numeric_evidence(text, field, value, quote):
    result = verify(text, field, value, quote)

    assert result["status"] == "verified"
