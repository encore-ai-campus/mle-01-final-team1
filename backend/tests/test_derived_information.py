from copy import deepcopy
from datetime import date, datetime

import pytest

from agent.profile.derived_information import (
    calculate_age,
    derive_age_information,
)
from agent.profile.result_validation import (
    validate_information_result,
)


AS_OF = date(2026, 12, 15)


def make_request(field="age", scope=None):
    return {
        "field": field,
        "requirement": "required",
        "scope": scope or {"scope_type": "global"},
    }


def make_birth_result(
    value="2000-03-15",
    status="available",
    scope=None,
    source="profile_db",
):
    result = {
        "field": "basic_profile.birth_date",
        "scope": scope or {"scope_type": "global"},
        "status": status,
    }

    if status == "available":
        result["value"] = value
        result["source"] = source

    return result


# 1. 정상적인 만 나이 계산
@pytest.mark.parametrize(
    "birth_date, expected",
    [
        ("2000-03-15", 26),
        ("2000-12-25", 25),
        ("2000-12-15", 26),
        ("2000-12-16", 25),
        ("2026-12-15", 0),
        ("1906-12-15", 120),
        (date(2000, 3, 15), 26),
    ],
)
def test_calculate_age(birth_date, expected):
    assert calculate_age(birth_date, AS_OF) == expected


# 2. 윤년 생년월일 처리
@pytest.mark.parametrize(
    "as_of, expected",
    [
        (date(2026, 2, 28), 25),
        (date(2026, 3, 1), 26),
        (date(2024, 2, 29), 24),
    ],
)
def test_leap_year_birth_date(as_of, expected):
    assert calculate_age("2000-02-29", as_of) == expected


# 3. 잘못된 생년월일 거부
@pytest.mark.parametrize(
    "birth_date",
    [
        "2027-01-01",
        "1900-01-01",
        "invalid",
        "2000-02-30",
        None,
        20000315,
        datetime(2000, 3, 15),
    ],
)
def test_invalid_birth_date(birth_date):
    with pytest.raises(ValueError):
        calculate_age(birth_date, AS_OF)


# 4. 잘못된 기준일 거부
@pytest.mark.parametrize(
    "as_of",
    [
        None,
        "2026-12-15",
        datetime(2026, 12, 15),
    ],
)
def test_invalid_reference_date(as_of):
    with pytest.raises(ValueError):
        calculate_age("2000-03-15", as_of)


# 5. 정상적인 파생 정보 반환
def test_derive_available_age():
    result = derive_age_information(
        make_request(),
        make_birth_result(),
        as_of=AS_OF,
    )

    assert result["status"] == "available"
    assert result["value"] == 26
    assert result["source"] == "profile_db"

    validate_information_result(result)


# 6. 생년월일 정보 상태 유지
@pytest.mark.parametrize(
    "status",
    [
        "missing",
        "not_loaded",
        "failed",
        "declined",
        "ambiguous",
        "invalid",
        "not_applicable",
    ],
)
def test_unavailable_birth_date(status):
    result = derive_age_information(
        make_request(),
        make_birth_result(status=status),
        as_of=AS_OF,
    )

    assert result["status"] == status
    assert "value" not in result

    validate_information_result(result)


# 7. 미래 생년월일 처리
def test_future_birth_date():
    result = derive_age_information(
        make_request(),
        make_birth_result("2027-01-01"),
        as_of=AS_OF,
    )

    assert result["status"] == "invalid"
    assert "value" not in result


# 8. 허용 범위를 초과하는 나이 처리
def test_age_out_of_range():
    result = derive_age_information(
        make_request(),
        make_birth_result("1900-01-01"),
        as_of=AS_OF,
    )

    assert result["status"] == "invalid"


# 9. 상담 목적별 Scope 유지
def test_scenario_scope():
    scope = {
        "scope_type": "scenario",
        "scope_id": "scenario_01",
    }

    result = derive_age_information(
        make_request(scope=scope),
        make_birth_result(scope=scope),
        as_of=AS_OF,
    )

    assert result["scope"] == scope
    assert result["value"] == 26


# 10. 서로 다른 Scope의 정보 사용 방지
def test_scope_mismatch():
    scope = {
        "scope_type": "scenario",
        "scope_id": "scenario_01",
    }

    with pytest.raises(ValueError):
        derive_age_information(
            make_request(scope=scope),
            make_birth_result(),
            as_of=AS_OF,
        )


# 11. 사용자 입력 출처 유지
def test_user_input_source():
    result = derive_age_information(
        make_request(),
        make_birth_result(source="user_input"),
        as_of=AS_OF,
    )

    assert result["source"] == "user_input"


# 12. 임시 시나리오 정보 출처 유지
def test_temporary_scenario_source():
    scope = {
        "scope_type": "scenario",
        "scope_id": "scenario_01",
    }

    result = derive_age_information(
        make_request(scope=scope),
        make_birth_result(
            scope=scope,
            source="temporary_scenario",
        ),
        as_of=AS_OF,
    )

    assert result["source"] == "temporary_scenario"


# 13. 파생 정보가 아닌 요청 거부
def test_non_derived_request():
    with pytest.raises(ValueError):
        derive_age_information(
            make_request(
                field="basic_profile.birth_date"
            ),
            make_birth_result(),
            as_of=AS_OF,
        )


# 14. 생년월일이 아닌 정보 거부
def test_wrong_dependency():
    birth_result = {
        "field": "financial_profile.monthly_net_income_krw",
        "scope": {"scope_type": "global"},
        "status": "available",
        "value": 2500000,
        "source": "profile_db",
    }

    with pytest.raises(ValueError):
        derive_age_information(
            make_request(),
            birth_result,
            as_of=AS_OF,
        )


# 15. 원본 데이터 보존
def test_original_data_not_modified():
    request = make_request()
    birth_result = make_birth_result()

    original_request = deepcopy(request)
    original_birth_result = deepcopy(birth_result)

    result = derive_age_information(
        request,
        birth_result,
        as_of=AS_OF,
    )

    result["scope"]["scope_type"] = "scenario"
    result["value"] = 99

    assert request == original_request
    assert birth_result == original_birth_result


# 16. 기준일에 따른 계산 결과 변경
def test_age_changes_with_reference_date():
    request = make_request()
    birth_result = make_birth_result("2000-12-15")

    before = derive_age_information(
        request,
        birth_result,
        as_of=date(2026, 12, 14),
    )

    after = derive_age_information(
        request,
        birth_result,
        as_of=date(2026, 12, 15),
    )

    assert before["value"] == 25
    assert after["value"] == 26