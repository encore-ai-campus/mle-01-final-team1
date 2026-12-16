from copy import deepcopy
from unittest.mock import Mock

import pytest

from agent.profile.information_reader import read_profile_information
from agent.profile.result_validation import validate_information_result


INCOME = "financial_profile.monthly_net_income_krw"
EXPENSE = "financial_profile.monthly_living_expenses_krw"
DEBT = "financial_profile.monthly_debt_payment_krw"


def make_request(field, requirement="required", scope=None):
    return {
        "field": field,
        "requirement": requirement,
        "scope": scope or {"scope_type": "global"},
    }


# 1. 정상적인 정보 조회
def test_available_information():
    reader = Mock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
        }
    })

    results = read_profile_information(
        [make_request(INCOME)], reader
    )

    assert results == [{
        "field": INCOME,
        "scope": {"scope_type": "global"},
        "status": "available",
        "value": 2500000,
        "source": "profile_db",
    }]

    reader.assert_called_once_with([INCOME])


# 2. DB에 값이 없는 경우
def test_missing_information():
    reader = Mock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": None,
        }
    })

    result = read_profile_information(
        [make_request(INCOME)], reader
    )[0]

    assert result["status"] == "missing"
    assert "value" not in result


# 3. 조회 결과에 필드가 없는 경우
def test_not_loaded_information():
    reader = Mock(return_value={
        "financial_profile": {}
    })

    result = read_profile_information(
        [make_request(INCOME)], reader
    )[0]

    assert result["status"] == "not_loaded"


# 4. 프로필 행 자체가 없는 경우
def test_empty_profile():
    reader = Mock(return_value={})

    result = read_profile_information(
        [make_request(INCOME)], reader
    )[0]

    assert result["status"] == "not_loaded"


# 5. DB 조회 실패
def test_database_failure():
    reader = Mock(
        side_effect=RuntimeError("Database connection failed")
    )

    result = read_profile_information(
        [make_request(INCOME)], reader
    )[0]

    assert result["status"] == "failed"
    assert result["reason"] == "profile_read_failed"
    assert "value" not in result


# 6. 잘못된 DB 응답 형식
@pytest.mark.parametrize("response", [None, [], "invalid"])
def test_invalid_response(response):
    reader = Mock(return_value=response)

    result = read_profile_information(
        [make_request(INCOME)], reader
    )[0]

    assert result["status"] == "failed"
    assert result["reason"] == "invalid_profile_response"


# 7. 잘못된 프로필 영역
@pytest.mark.parametrize("domain", [None, [], "invalid"])
def test_invalid_profile_domain(domain):
    reader = Mock(return_value={
        "financial_profile": domain
    })

    result = read_profile_information(
        [make_request(INCOME)], reader
    )[0]

    assert result["status"] == "invalid"


# 8. 잘못된 프로필 값
@pytest.mark.parametrize(
    "value",
    [-100, "2500000", True, 2500000.5],
)
def test_invalid_profile_value(value):
    reader = Mock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": value,
        }
    })

    result = read_profile_information(
        [make_request(INCOME)], reader
    )[0]

    assert result["status"] == "invalid"
    assert "value" not in result


# 9. 0원도 유효한 정보로 처리
def test_zero_is_available():
    reader = Mock(return_value={
        "financial_profile": {
            "monthly_debt_payment_krw": 0,
        }
    })

    result = read_profile_information(
        [make_request(DEBT)], reader
    )[0]

    assert result["status"] == "available"
    assert result["value"] == 0


# 10. 여러 필드 한 번에 조회
def test_multiple_fields():
    reader = Mock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
            "monthly_living_expenses_krw": None,
        }
    })

    results = read_profile_information(
        [
            make_request(INCOME),
            make_request(EXPENSE),
            make_request(DEBT, "optional"),
        ],
        reader,
    )

    assert [r["status"] for r in results] == [
        "available",
        "missing",
        "not_loaded",
    ]

    reader.assert_called_once_with([
        INCOME, EXPENSE, DEBT
    ])


# 11. 동일 필드의 중복 DB 조회 방지
def test_same_field_different_scopes():
    reader = Mock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
        }
    })

    requests = [
        make_request(INCOME),
        make_request(
            INCOME,
            scope={
                "scope_type": "scenario",
                "scope_id": "scenario_01",
            },
        ),
    ]

    results = read_profile_information(requests, reader)

    assert len(results) == 2
    assert results[0]["scope"] != results[1]["scope"]

    reader.assert_called_once_with([INCOME])


# 12. 필드 별칭 처리
def test_field_alias():
    reader = Mock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
        }
    })

    result = read_profile_information(
        [make_request("monthly_net_income_krw")],
        reader,
    )[0]

    assert result["field"] == INCOME
    reader.assert_called_once_with([INCOME])


# 13. 상담 전용 정보는 DB 조회 대상에서 제외
def test_consultation_field_rejected():
    reader = Mock()

    with pytest.raises(ValueError):
        read_profile_information(
            [make_request("term_months")],
            reader,
        )

    reader.assert_not_called()


# 14. 파생 정보는 DB 직접 조회 대상에서 제외
def test_derived_field_rejected():
    reader = Mock()

    with pytest.raises(ValueError):
        read_profile_information(
            [make_request("age")],
            reader,
        )

    reader.assert_not_called()


# 15. 존재하지 않는 필드 거부
def test_unknown_field_rejected():
    reader = Mock()

    with pytest.raises(ValueError):
        read_profile_information(
            [make_request("unknown_field")],
            reader,
        )

    reader.assert_not_called()


# 16. 조회 대상이 없는 경우
def test_empty_requests():
    reader = Mock()

    assert read_profile_information([], reader) == []

    reader.assert_not_called()


# 17. 원본 요청 및 DB 응답 보존
def test_original_data_not_modified():
    requests = [make_request(INCOME)]

    profile = {
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
        }
    }

    original_requests = deepcopy(requests)
    original_profile = deepcopy(profile)

    reader = Mock(return_value=profile)

    results = read_profile_information(requests, reader)

    results[0]["scope"]["scope_type"] = "scenario"
    results[0]["value"] = 999

    assert requests == original_requests
    assert profile == original_profile


# 18. 신규 응답 계약 준수
def test_result_contract():
    reader = Mock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
            "monthly_living_expenses_krw": None,
        }
    })

    results = read_profile_information(
        [
            make_request(INCOME),
            make_request(EXPENSE),
            make_request(DEBT),
        ],
        reader,
    )

    for result in results:
        validate_information_result(result)


# 19. DB 예외의 민감한 정보 노출 방지
def test_database_error_not_exposed():
    reader = Mock(
        side_effect=RuntimeError("password=secret")
    )

    results = read_profile_information(
        [make_request(INCOME)], reader
    )

    assert "secret" not in str(results)
    assert results[0]["status"] == "failed"


# 20. 여러 필드 조회 중 DB 실패
def test_multiple_fields_database_failure():
    reader = Mock(side_effect=RuntimeError())

    results = read_profile_information(
        [
            make_request(INCOME),
            make_request(EXPENSE),
        ],
        reader,
    )

    assert len(results) == 2
    assert all(
        result["status"] == "failed"
        for result in results
    )

    for result in results:
        validate_information_result(result)