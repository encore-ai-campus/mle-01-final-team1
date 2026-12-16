from copy import deepcopy
from datetime import date, datetime

import pytest

from agent.profile.cross_field_validation import (
    BIRTH_DATE,
    AGE,
    SIDO,
    SIGUNGU,
    TOTAL_ASSETS,
    AVAILABLE_ASSETS,
    TOTAL_DEBT,
    MONTHLY_DEBT_PAYMENT,
    check_region_consistency,
    validate_cross_fields,
)


AS_OF = date(2026, 12, 15)


CODEBOOK = {
    "source": "test_codebook",
    "regions": {
        "11440": {
            "sido": "서울특별시",
            "sigungu": "마포구",
        },
        "11140": {
            "sido": "서울특별시",
            "sigungu": "중구",
        },
        "41110": {
            "sido": "경기도",
            "sigungu": "수원시",
        },
        "41111": {
            "sido": "경기도",
            "sigungu": "수원시 장안구",
        },
        "26110": {
            "sido": "부산광역시",
            "sigungu": "중구",
        },
        "26710": {
            "sido": "부산광역시",
            "sigungu": "기장군",
        },
        "51000": {
            "sido": "강원특별자치도",
            "sigungu": "춘천시",
        },
        "29000": {
            "sido": "전남광주통합특별시",
            "sigungu": "광산구",
        },
        "46000": {
            "sido": "전남광주통합특별시",
            "sigungu": "영암군",
        },
    },
}


def validate(values, codebook=CODEBOOK):
    return validate_cross_fields(
        values,
        as_of=AS_OF,
        codebook=codebook,
    )


# 1. Valid birth dates and ages

@pytest.mark.parametrize(
    "birth,age",
    [
        ("2000-03-15", 26),
        ("2000-12-15", 26),
        ("2000-12-16", 25),
        ("2000-02-29", 26),
        ("2026-12-15", 0),
        ("1906-12-15", 120),
    ],
)
def test_consistent_birth_date_and_age(birth, age):
    assert validate({
        BIRTH_DATE: birth,
        AGE: age,
    }) == []


# 2. Invalid birth dates

@pytest.mark.parametrize(
    "birth",
    [
        "2026-12-16",
        "2030-01-01",
        "1900-01-01",
        "2001-02-29",
        "2000-13-01",
        "invalid",
    ],
)
def test_invalid_birth_date(birth):
    issues = validate({BIRTH_DATE: birth})

    assert len(issues) == 1
    assert issues[0]["status"] == "inconsistent"
    assert BIRTH_DATE in issues[0]["fields"]


# 3. Birth date and age mismatch

@pytest.mark.parametrize(
    "birth,age",
    [
        ("2000-03-15", 30),
        ("2000-12-16", 26),
        ("2000-12-15", 25),
        ("1990-01-01", 20),
        ("2026-12-15", 1),
    ],
)
def test_birth_date_age_mismatch(birth, age):
    issues = validate({
        BIRTH_DATE: birth,
        AGE: age,
    })

    assert issues == [{
        "fields": [BIRTH_DATE, AGE],
        "status": "inconsistent",
        "reason": "birth_date_age_mismatch",
    }]


# 4. Consistent regions

@pytest.mark.parametrize(
    "sido,sigungu",
    [
        ("서울특별시", "마포구"),
        ("서울", "마포구"),
        ("서울특별시", "중구"),
        ("부산광역시", "중구"),
        ("부산", "기장군"),
        ("경기도", "수원시"),
        ("경기", "수원시 장안구"),
        ("강원도", "춘천시"),
        ("강원특별자치도", "춘천시"),
        ("광주광역시", "광산구"),
        ("전라남도", "영암군"),
        ("전남광주통합특별시", "광산구"),
    ],
)
def test_consistent_region(sido, sigungu):
    assert check_region_consistency(
        sido, sigungu, CODEBOOK
    ) == "consistent"


# 5. Inconsistent regions

@pytest.mark.parametrize(
    "sido,sigungu",
    [
        ("서울특별시", "수원시"),
        ("경기도", "마포구"),
        ("부산광역시", "마포구"),
        ("서울특별시", "기장군"),
        ("경기도", "춘천시"),
        ("강원특별자치도", "수원시"),
        ("광주광역시", "영암군"),
        ("전라남도", "광산구"),
    ],
)
def test_inconsistent_region(sido, sigungu):
    assert check_region_consistency(
        sido, sigungu, CODEBOOK
    ) == "inconsistent"


# 6. Regions without sufficient evidence

@pytest.mark.parametrize(
    "sido,sigungu",
    [
        ("서울특별시", "없는구"),
        ("세종특별자치시", "마포구"),
        ("알수없는지역", "마포구"),
        ("", "마포구"),
        ("서울특별시", ""),
        (None, "마포구"),
        ("서울특별시", None),
    ],
)
def test_unverified_region(sido, sigungu):
    assert check_region_consistency(
        sido, sigungu, CODEBOOK
    ) == "unverified"


# 7. Missing or invalid codebook

@pytest.mark.parametrize(
    "codebook",
    [
        None,
        {},
        [],
        {"regions": {}},
        {"regions": []},
        {"regions": {"1": None}},
        {"regions": {"1": {"sigungu": "마포구"}}},
        {"regions": {"1": {"sido": "서울특별시",
                           "sigungu": 123}}},
    ],
)
def test_invalid_codebook(codebook):
    assert check_region_consistency(
        "서울특별시",
        "마포구",
        codebook,
    ) == "unverified"


# 8. Region validation integration

@pytest.mark.parametrize(
    "sido,sigungu,status,reason",
    [
        (
            "서울특별시", "수원시",
            "inconsistent", "region_mismatch",
        ),
        (
            "서울특별시", "없는구",
            "unverified", "region_not_verified",
        ),
        (
            "세종특별자치시", "마포구",
            "unverified", "region_not_verified",
        ),
    ],
)
def test_region_validation(sido, sigungu, status, reason):
    assert validate({
        SIDO: sido,
        SIGUNGU: sigungu,
    }) == [{
        "fields": [SIDO, SIGUNGU],
        "status": status,
        "reason": reason,
    }]


# 9. Consistent assets

@pytest.mark.parametrize(
    "total,available",
    [
        (0, 0),
        (5000000, 0),
        (5000000, 5000000),
        (10000000, 5000000),
        (150000000, 3000000),
    ],
)
def test_consistent_assets(total, available):
    assert validate({
        TOTAL_ASSETS: total,
        AVAILABLE_ASSETS: available,
    }) == []


# 10. Inconsistent assets

@pytest.mark.parametrize(
    "total,available",
    [
        (0, 1000000),
        (5000000, 10000000),
        (1000000, 1000001),
        (100000000, 150000000),
    ],
)
def test_inconsistent_assets(total, available):
    assert validate({
        TOTAL_ASSETS: total,
        AVAILABLE_ASSETS: available,
    }) == [{
        "fields": [TOTAL_ASSETS, AVAILABLE_ASSETS],
        "status": "inconsistent",
        "reason": "available_assets_exceed_total_assets",
    }]


# 11. Consistent debt information

@pytest.mark.parametrize(
    "total,payment",
    [
        (0, 0),
        (10000000, 0),
        (10000000, 300000),
        (1000000, 1000000),
        (1000000, 1500000),
    ],
)
def test_consistent_debt(total, payment):
    assert validate({
        TOTAL_DEBT: total,
        MONTHLY_DEBT_PAYMENT: payment,
    }) == []


# 12. Debt requiring clarification

@pytest.mark.parametrize(
    "payment",
    [1, 300000, 500000, 1000000],
)
def test_debt_payment_without_total_debt(payment):
    assert validate({
        TOTAL_DEBT: 0,
        MONTHLY_DEBT_PAYMENT: payment,
    }) == [{
        "fields": [TOTAL_DEBT, MONTHLY_DEBT_PAYMENT],
        "status": "inconsistent",
        "reason": "debt_payment_without_total_debt",
    }]


# 13. Missing information

@pytest.mark.parametrize(
    "values",
    [
        {},
        {BIRTH_DATE: None},
        {AGE: 26},
        {SIDO: "서울특별시"},
        {SIGUNGU: "마포구"},
        {TOTAL_ASSETS: 5000000},
        {AVAILABLE_ASSETS: 10000000},
        {TOTAL_DEBT: 0},
        {MONTHLY_DEBT_PAYMENT: 300000},
        {TOTAL_ASSETS: None, AVAILABLE_ASSETS: 1000000},
    ],
)
def test_missing_information(values):
    assert validate(values) == []


# 14. Invalid individual values

@pytest.mark.parametrize(
    "field,value",
    [
        (AGE, -1),
        (AGE, 121),
        (AGE, True),
        (AGE, "26"),
        (TOTAL_ASSETS, -100),
        (AVAILABLE_ASSETS, True),
        (TOTAL_DEBT, -1),
        (MONTHLY_DEBT_PAYMENT, "300000"),
    ],
)
def test_invalid_field_value(field, value):
    assert validate({field: value}) == [{
        "fields": [field],
        "status": "inconsistent",
        "reason": "invalid_field_value",
    }]


# 15. Plausible financial and employment situations

@pytest.mark.parametrize(
    "values",
    [
        {
            "financial_profile.monthly_net_income_krw": 2000000,
            "financial_profile.monthly_living_expenses_krw": 2500000,
        },
        {
            "financial_profile.monthly_net_income_krw": 1000000,
            "financial_profile.reported_monthly_savings_capacity_krw": 1500000,
        },
        {
            "basic_profile.employment_status": "unemployed",
            "basic_profile.has_regular_income": True,
        },
    ],
)
def test_plausible_situations(values):
    assert validate(values) == []


# 16. Multiple independent issues

def test_multiple_issues():
    issues = validate({
        BIRTH_DATE: "2000-03-15",
        AGE: 30,
        SIDO: "서울특별시",
        SIGUNGU: "수원시",
        TOTAL_ASSETS: 5000000,
        AVAILABLE_ASSETS: 10000000,
        TOTAL_DEBT: 0,
        MONTHLY_DEBT_PAYMENT: 300000,
    })

    assert len(issues) == 4

    assert {issue["reason"] for issue in issues} == {
        "birth_date_age_mismatch",
        "region_mismatch",
        "available_assets_exceed_total_assets",
        "debt_payment_without_total_debt",
    }


# 17. Input preservation

def test_original_values_not_modified():
    values = {
        TOTAL_ASSETS: 5000000,
        AVAILABLE_ASSETS: 10000000,
    }

    original = deepcopy(values)

    validate(values)

    assert values == original


def test_original_codebook_not_modified():
    original = deepcopy(CODEBOOK)

    validate({
        SIDO: "서울특별시",
        SIGUNGU: "마포구",
    })

    assert CODEBOOK == original


# 18. Invalid function inputs

@pytest.mark.parametrize("values", [None, [], "profile", 123])
def test_invalid_values_input(values):
    with pytest.raises(TypeError):
        validate(values)


@pytest.mark.parametrize(
    "as_of",
    [None, "2026-12-15", datetime(2026, 12, 15)],
)
def test_invalid_reference_date(as_of):
    with pytest.raises(ValueError):
        validate_cross_fields({}, as_of=as_of)
