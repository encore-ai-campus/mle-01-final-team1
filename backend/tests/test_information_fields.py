import pytest

from agent.profile.information_fields import (
    resolve_information_field,
    is_known_information_field,
)


@pytest.mark.parametrize(
    "field, expected",
    [
        ("region_sigungu", "basic_profile.region_sigungu"),
        ("birth_date", "basic_profile.birth_date"),
        (
            "monthly_net_income_krw",
            "financial_profile.monthly_net_income_krw",
        ),
        (
            "reported_monthly_savings_capacity_krw",
            "financial_profile.reported_monthly_savings_capacity_krw",
        ),
        ("financial_profile.holdings", "financial_profile.holdings"),
    ],
)
def test_profile_field(field, expected):
    result = resolve_information_field(field)

    assert result["field"] == expected
    assert result["category"] == "profile"


@pytest.mark.parametrize(
    "field",
    [
        "monthly_contribution_krw",
        "term_months",
        "loan_amount_krw",
        "horizon_months",
        "monthly_budget_krw",
        "target_amount_krw",
    ],
)
def test_consultation_field(field):
    result = resolve_information_field(field)

    assert result["field"] == field
    assert result["category"] == "consultation"


@pytest.mark.parametrize(
    "field",
    ["age", "basic_profile.age"],
)
def test_derived_age(field):
    result = resolve_information_field(field)

    assert result["field"] == "basic_profile.age"
    assert result["category"] == "derived"


def test_consultation_goals():
    result = resolve_information_field("goals")

    assert result["category"] == "consultation"


def test_saved_profile_goals():
    result = resolve_information_field("basic_profile.goals")

    assert result["category"] == "profile"


@pytest.mark.parametrize(
    "field",
    [
        "",
        "unknown_field",
        "user_id",
        "password",
        "financial_profile.version",
        "basic_profile.snapshot_at",
    ],
)
def test_unknown_or_protected_field(field):
    with pytest.raises(ValueError):
        resolve_information_field(field)


def test_known_information_field():
    assert is_known_information_field("term_months") is True
    assert is_known_information_field("unknown_field") is False