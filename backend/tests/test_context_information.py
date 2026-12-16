from datetime import date
from unittest.mock import MagicMock

import pytest

from agent.profile.context_information import (
    collect_context_information,
)


AS_OF = date(2026, 12, 16)
GLOBAL = {"scope_type": "global"}

CONSULTATION = {
    "scope_type": "consultation",
    "scope_id": "consultation_01",
}

SCENARIO = {
    "scope_type": "scenario",
    "scope_id": "scenario_01",
}

INCOME = "financial_profile.monthly_net_income_krw"
DEBT = "financial_profile.monthly_debt_payment_krw"


def request(field, scope=None, **kwargs):
    return {
        "field": field,
        "scope": GLOBAL.copy() if scope is None else scope.copy(),
        "requirement": "required",
        **kwargs,
    }


def observation(
    field=INCOME,
    value=3000000,
    scope=None,
    source="profile_db",
):
    return {
        "field": field,
        "scope": GLOBAL.copy() if scope is None else scope.copy(),
        "status": "available",
        "value": value,
        "source": source,
    }


@pytest.fixture
def reader():
    return MagicMock(return_value={
        "financial_profile": {
            "monthly_net_income_krw": 2500000,
            "monthly_debt_payment_krw": 0,
        },
        "basic_profile": {
            "birth_date": "2000-01-01",
            "has_regular_income": True,
        },
    })


def collect(reader, requests, observations=None):
    return collect_context_information(
        requests,
        observations or [],
        reader,
        as_of=AS_OF,
    )


def test_existing_information_reused(reader):
    result = collect(
        reader,
        [request(INCOME)],
        [observation()],
    )

    assert result[0]["value"] == 3000000
    reader.assert_not_called()


def test_missing_profile_loaded(reader):
    result = collect(reader, [request(INCOME)])

    assert result[0]["value"] == 2500000

    reader.assert_called_once_with([INCOME])


def test_only_unloaded_field_read(reader):
    result = collect(
        reader,
        [request(INCOME), request(DEBT)],
        [observation()],
    )

    assert len(result) == 2
    reader.assert_called_once_with([DEBT])


def test_batch_profile_read(reader):
    collect(
        reader,
        [request(INCOME), request(DEBT)],
    )

    reader.assert_called_once_with([INCOME, DEBT])


def test_latest_user_information_priority(reader):
    result = collect(
        reader,
        [request(INCOME)],
        [
            observation(value=2500000),
            observation(
                value=3000000,
                source="user_input",
            ),
        ],
    )

    assert result[0]["value"] == 3000000
    reader.assert_not_called()


def test_global_profile_fallback(reader):
    result = collect(
        reader,
        [request(INCOME, CONSULTATION)],
        [observation()],
    )

    assert result[0]["value"] == 3000000
    assert result[0]["scope"] == CONSULTATION

    reader.assert_not_called()


def test_scenario_override(reader):
    result = collect(
        reader,
        [request(INCOME, SCENARIO)],
        [
            observation(),
            observation(
                value=4000000,
                scope=SCENARIO,
                source="temporary_scenario",
            ),
        ],
    )

    assert result[0]["value"] == 4000000
    reader.assert_not_called()


def test_scenario_not_promoted_to_global(reader):
    result = collect(
        reader,
        [request(INCOME)],
        [
            observation(
                value=4000000,
                scope=SCENARIO,
                source="temporary_scenario",
            ),
        ],
    )

    assert result[0]["value"] == 2500000


def test_consultation_information_missing(reader):
    result = collect(
        reader,
        [request("term_months", CONSULTATION)],
    )

    assert result[0]["status"] == "missing"
    reader.assert_not_called()


def test_consultation_information_available(reader):
    result = collect(
        reader,
        [request("term_months", CONSULTATION)],
        [
            observation(
                field="term_months",
                value=24,
                scope=CONSULTATION,
                source="user_input",
            ),
        ],
    )

    assert result[0]["value"] == 24
    reader.assert_not_called()


def test_derive_age(reader):
    result = collect(
        reader,
        [request("basic_profile.age")],
    )

    age = next(
        item for item in result
        if item["field"] == "basic_profile.age"
    )

    assert age["value"] == 26

    reader.assert_called_once_with([
        "basic_profile.birth_date"
    ])


def test_reported_age_reused(reader):
    result = collect(
        reader,
        [request("basic_profile.age")],
        [
            observation(
                field="basic_profile.age",
                value=26,
                source="user_input",
            ),
        ],
    )

    assert result[0]["value"] == 26
    reader.assert_not_called()


def test_condition_dependency_loaded(reader):
    result = collect(
        reader,
        [
            request(
                INCOME,
                requirement="conditional",
                condition={
                    "field": "basic_profile.has_regular_income",
                    "operator": "equals",
                    "value": True,
                },
            )
        ],
    )

    assert {
        item["field"] for item in result
    } == {
        INCOME,
        "basic_profile.has_regular_income",
    }

    reader.assert_called_once()


def test_zero_value_preserved(reader):
    result = collect(reader, [request(DEBT)])

    assert result[0]["status"] == "available"
    assert result[0]["value"] == 0


@pytest.mark.parametrize("status", [
    "declined",
    "ambiguous",
    "invalid",
])
def test_unresolved_user_information_not_replaced(
    reader, status
):
    result = collect(
        reader,
        [request(INCOME)],
        [{
            "field": INCOME,
            "scope": GLOBAL.copy(),
            "status": status,
            "source": "user_input",
        }],
    )

    assert result[0]["status"] == status
    reader.assert_not_called()


def test_database_failure(reader):
    reader.side_effect = RuntimeError()

    result = collect(
        reader,
        [request(INCOME)],
    )

    assert result[0]["status"] == "failed"


def test_empty_requests(reader):
    assert collect(reader, []) == []
    reader.assert_not_called()
