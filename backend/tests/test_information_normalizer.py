from copy import deepcopy

import pytest

from agent.profile.information_normalizer import (
    normalize_value,
    normalize_information,
    normalize_extracted_information,
    AmbiguousValueError,
)
from agent.profile.extraction_validation import (
    validate_normalized_information,
    ExtractionContractError,
)
from agent.supervisor.contracts import SupervisorContractError


@pytest.mark.parametrize(
    "field,raw,expected",
    [
        ("age", 26, 26),
        ("age", "26", 26),
        ("age", "26살", 26),
        ("age", "26세", 26),
        ("age", 0, 0),
        ("age", 120, 120),
        ("birth_date", "2000년 3월 15일", "2000-03-15"),
        ("birth_date", "2000-03-15", "2000-03-15"),
        ("birth_date", "2000년 2월 29일", "2000-02-29"),
        ("household_size", 1, 1),
        ("household_size", "2명", 2),
        ("household_size", "3인", 3),
        ("region_sido", "서울", "서울특별시"),
        ("region_sido", "서울시", "서울특별시"),
        ("region_sido", "서울특별시", "서울특별시"),
        ("region_sido", "경기", "경기도"),
        ("region_sido", "부산", "부산광역시"),
        ("region_sido", "제주도", "제주특별자치도"),
        ("region_sigungu", "마포구", "마포구"),
        ("region_sigungu", " 마포구 ", "마포구"),
        ("employment_status", "직장인", "employed"),
        ("employment_status", "자영업자", "self_employed"),
        ("employment_status", "대학생", "student"),
        ("employment_status", "취업 준비 중", "job_seeking"),
        ("employment_status", "무직", "unemployed"),
        ("employment_status", "other", "other"),
        ("owns_home", True, True),
        ("owns_home", False, False),
        ("has_regular_income", True, True),
        ("has_regular_income", False, False),
        ("marital_status", "미혼", "single"),
        ("marital_status", "기혼", "married"),
        ("marital_status", "single", "single"),
        ("marital_status", "married", "married"),
        ("monthly_net_income_krw", "250만원", 2500000),
        ("annual_gross_income_krw", "3600만원", 36000000),
        ("monthly_living_expenses_krw", "100만원", 1000000),
        ("reported_monthly_savings_capacity_krw", "50만원", 500000),
        ("total_assets_krw", "1억 5000만원", 150000000),
        ("available_assets_krw", "300만원", 3000000),
        ("total_debt_krw", 0, 0),
        ("monthly_debt_payment_krw", "30만원", 300000),
        ("monthly_net_income_krw", "250.5만원", 2505000),
        ("monthly_net_income_krw", "2,500,000원", 2500000),
    ],
)
def test_normalize_valid_value(field, raw, expected):
    result = normalize_value(field, raw)
    assert result == expected
    assert type(result) is type(expected)


@pytest.mark.parametrize(
    "field,raw",
    [
        ("age", -1),
        ("age", 121),
        ("age", True),
        ("age", 26.5),
        ("age", "26.5"),
        ("age", "abc"),
        ("household_size", 0),
        ("household_size", -1),
        ("household_size", True),
        ("birth_date", "2001-02-29"),
        ("birth_date", "2000-13-01"),
        ("birth_date", "2000년"),
        ("birth_date", "2000-03"),
        ("birth_date", 20000315),
        ("region_sido", "없는지역"),
        ("region_sido", 123),
        ("region_sigungu", ""),
        ("region_sigungu", 123),
        ("employment_status", "unknown"),
        ("employment_status", 123),
        ("owns_home", 1),
        ("owns_home", "false"),
        ("has_regular_income", 0),
        ("has_regular_income", "없음"),
        ("marital_status", "unknown"),
        ("marital_status", 123),
        ("monthly_net_income_krw", -100),
        ("monthly_net_income_krw", True),
        ("monthly_net_income_krw", 100.5),
        ("monthly_net_income_krw", "250"),
        ("monthly_net_income_krw", "2,50만원"),
        ("monthly_net_income_krw", 10**15 + 1),
        ("reported_monthly_savings_capacity_krw", 100000001),
        ("total_assets_krw", None),
    ],
)
def test_normalize_invalid_value(field, raw):
    with pytest.raises((ValueError, SupervisorContractError)):
        normalize_value(field, raw)


@pytest.mark.parametrize(
    "field,raw",
    [
        ("age", "25~30"),
        ("age", "26세 이상"),
        ("monthly_net_income_krw", "250~300만원"),
        ("monthly_living_expenses_krw", "100만원 이하"),
        ("region_sido", "광주"),
        ("region_sido", "광주시"),
    ],
)
def test_normalize_ambiguous_value(field, raw):
    with pytest.raises(AmbiguousValueError):
        normalize_value(field, raw)


def make_candidate(**overrides):
    candidate = {
        "field": "age",
        "raw_value": 26,
        "quote": "26살",
        "method": "rule",
        "subject": "self",
        "context": "actual",
        "assertion": "statement",
        "turn_id": "turn-001",
    }
    candidate.update(overrides)
    return candidate


def normalize(candidate, text="저는 26살입니다."):
    return normalize_information(
        candidate,
        user_text=text,
        turn_id="turn-001",
    )


def test_normalized_information_success():
    result = normalize(make_candidate())

    assert result["field"] == "basic_profile.age"
    assert result["value"] == 26
    assert result["status"] == "extracted"
    assert "raw_value" not in result
    assert "reason" not in result


def test_preserve_metadata():
    candidate = make_candidate(
        method="llm",
        subject="other",
        context="hypothetical",
        assertion="question",
    )

    result = normalize(candidate)

    for key in (
        "quote", "method", "subject",
        "context", "assertion", "turn_id",
    ):
        assert result[key] == candidate[key]


def test_preserve_scope():
    candidate = make_candidate(
        scope={
            "scope_type": "scenario",
            "scope_id": "scenario-001",
        }
    )

    result = normalize(candidate)

    assert result["scope"] == candidate["scope"]
    assert result["scope"] is not candidate["scope"]


def test_original_not_modified():
    candidate = make_candidate()
    original = deepcopy(candidate)

    normalize(candidate)

    assert candidate == original


def test_invalid_information():
    result = normalize(
        make_candidate(raw_value=150, quote="150살"),
        "저는 150살입니다.",
    )

    assert result["status"] == "invalid"
    assert result["reason"] == "invalid_value"
    assert "value" not in result


def test_ambiguous_information():
    result = normalize(
        make_candidate(
            raw_value="25~30",
            quote="25~30살",
        ),
        "25~30살입니다.",
    )

    assert result["status"] == "ambiguous"
    assert result["reason"] == "ambiguous_value"
    assert "value" not in result


def test_other_person_is_not_removed():
    result = normalize(
        make_candidate(subject="other"),
        "친구는 26살입니다.",
    )

    assert result["status"] == "extracted"
    assert result["subject"] == "other"


def test_multiple_candidates():
    extraction = {
        "status": "completed",
        "information": [
            make_candidate(),
            make_candidate(
                raw_value=28,
                quote="28살",
                subject="other",
            ),
        ],
    }

    results = normalize_extracted_information(
        extraction,
        user_text="저는 26살이고 친구는 28살입니다.",
        turn_id="turn-001",
    )

    assert len(results) == 2
    assert results[0]["value"] == 26
    assert results[1]["value"] == 28
    assert results[1]["subject"] == "other"


def test_empty_extraction():
    results = normalize_extracted_information(
        {"status": "completed", "information": []},
        user_text="안녕하세요.",
        turn_id="turn-001",
    )

    assert results == []


def test_failed_extraction():
    results = normalize_extracted_information(
        {"status": "failed", "information": []},
        user_text="안녕하세요.",
        turn_id="turn-001",
    )

    assert results == []
