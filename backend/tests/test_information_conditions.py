import pytest

from agent.profile.information_conditions import (
    evaluate_condition,
)


@pytest.mark.parametrize(
    "value, expected",
    [
        (True, "matched"),
        (False, "not_matched"),
    ],
)
def test_equals(value, expected):
    condition = {
        "field": "has_regular_income",
        "operator": "equals",
        "value": True,
    }

    assert evaluate_condition(
        condition,
        status="available",
        value=value,
    ) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        (0, "not_matched"),
        (200000, "matched"),
    ],
)
def test_not_equals(value, expected):
    condition = {
        "field": "monthly_debt_payment_krw",
        "operator": "not_equals",
        "value": 0,
    }

    assert evaluate_condition(
        condition,
        status="available",
        value=value,
    ) == expected


@pytest.mark.parametrize(
    "field, value",
    [
        ("monthly_debt_payment_krw", 0),
        ("owns_home", False),
        ("financial_profile.liabilities", []),
        ("monthly_net_income_krw", 2500000),
    ],
)
def test_exists_with_available_value(field, value):
    condition = {
        "field": field,
        "operator": "exists",
    }

    assert evaluate_condition(
        condition,
        status="available",
        value=value,
    ) == "matched"


@pytest.mark.parametrize(
    "status",
    [
        "missing",
        "not_loaded",
        "failed",
        "declined",
        "ambiguous",
        "invalid",

    ],
)
def test_unknown_comparison(status):
    condition = {
        "field": "has_regular_income",
        "operator": "equals",
        "value": True,
    }

    assert evaluate_condition(
        condition,
        status=status,
    ) == "unknown"


def test_exists_with_missing_information():
    condition = {
        "field": "monthly_net_income_krw",
        "operator": "exists",
    }

    assert evaluate_condition(
        condition,
        status="missing",
    ) == "not_matched"


@pytest.mark.parametrize(
    "status",
    ["not_loaded", "failed", "declined"],
)
def test_exists_with_unknown_information(status):
    condition = {
        "field": "monthly_net_income_krw",
        "operator": "exists",
    }

    assert evaluate_condition(
        condition,
        status=status,
    ) == "unknown"


@pytest.mark.parametrize(
    "value",
    [None, -100000, True, "250만원"],
)
def test_invalid_actual_value(value):
    condition = {
        "field": "monthly_net_income_krw",
        "operator": "exists",
    }

    assert evaluate_condition(
        condition,
        status="available",
        value=value,
    ) == "unknown"


def test_invalid_expected_value():
    condition = {
        "field": "has_regular_income",
        "operator": "equals",
        "value": 1,
    }

    with pytest.raises(ValueError):
        evaluate_condition(
            condition,
            status="available",
            value=True,
        )


@pytest.mark.parametrize(
    "operator",
    ["equals", "not_equals", "exists"],
)
def test_not_applicable_condition(operator):
    condition = {
        "field": "has_regular_income",
        "operator": operator,
    }

    if operator != "exists":
        condition["value"] = True

    assert evaluate_condition(
        condition,
        status="not_applicable",
    ) == "not_matched"
