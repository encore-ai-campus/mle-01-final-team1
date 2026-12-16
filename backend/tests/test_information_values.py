import pytest

from agent.profile.information_values import (
    validate_information_value,
)


@pytest.mark.parametrize(
    "field, value",
    [
        ("monthly_net_income_krw", 2500000),
        ("monthly_living_expenses_krw", 1500000),
        ("monthly_debt_payment_krw", 0),
        ("owns_home", False),
        ("has_regular_income", True),
        ("household_size", 1),
        ("region_sigungu", "마포구"),
        ("financial_profile.liabilities", []),
    ],
)
def test_valid_profile_value(field, value):
    validate_information_value(field, value)


@pytest.mark.parametrize(
    "field, value",
    [
        ("monthly_net_income_krw", -1000000),
        ("monthly_living_expenses_krw", -500000),
        ("monthly_debt_payment_krw", True),
        ("monthly_net_income_krw", "250만원"),
        ("owns_home", 1),
        ("household_size", 0),
        ("household_size", -1),
        ("monthly_net_income_krw", None),
    ],
)
def test_invalid_profile_value(field, value):
    with pytest.raises(ValueError):
        validate_information_value(field, value)


@pytest.mark.parametrize(
    "field, value",
    [
        ("monthly_contribution_krw", 500000),
        ("monthly_contribution_krw", 0),
        ("term_months", 24),
        ("horizon_months", 36),
        ("loan_amount_krw", 10000000),
        ("contract_rate_pct", 3.5),
        ("contract_rate_pct", 0),
    ],
)
def test_valid_consultation_value(field, value):
    validate_information_value(field, value)


@pytest.mark.parametrize(
    "field, value",
    [
        ("monthly_contribution_krw", -500000),
        ("monthly_contribution_krw", True),
        ("monthly_contribution_krw", "50만원"),
        ("term_months", 0),
        ("term_months", -12),
        ("term_months", 601),
        ("term_months", True),
        ("term_months", "24개월"),
        ("contract_rate_pct", -1),
        ("contract_rate_pct", 101),
        ("contract_rate_pct", float("inf")),
        ("contract_rate_pct", float("nan")),
    ],
)
def test_invalid_consultation_value(field, value):
    with pytest.raises(ValueError):
        validate_information_value(field, value)


@pytest.mark.parametrize("value", [0, 26, 120])
def test_valid_age(value):
    validate_information_value("age", value)


@pytest.mark.parametrize(
    "value",
    [-1, 121, True, "26", None],
)
def test_invalid_age(value):
    with pytest.raises(ValueError):
        validate_information_value("age", value)


def test_valid_consultation_goals():
    validate_information_value(
        "goals",
        [
            {
                "label": "전세자금",
                "amount_krw": 30000000,
                "term_months": 36,
            },
            {
                "label": "비상금",
                "amount_krw": 5000000,
                "term_months": 12,
            },
        ],
    )


def test_invalid_consultation_goals():
    with pytest.raises(ValueError):
        validate_information_value("goals", [])


def test_unknown_field():
    with pytest.raises(ValueError):
        validate_information_value("unknown_field", 100)