from copy import deepcopy

import pytest

from agent.profile.contract_validation import ProfileContractError
from agent.profile.information_dependencies import (
    request_key,
    condition_key,
    order_information_requests,
    validate_information_dependencies,
)


HOME = "basic_profile.owns_home"
INCOME = "financial_profile.monthly_net_income_krw"
DEBT = "financial_profile.total_debt_krw"
ASSETS = "financial_profile.total_assets_krw"
PAYMENT = "financial_profile.monthly_debt_payment_krw"

GLOBAL = {"scope_type": "global"}


def request(field, requirement="required", scope=None):
    return {
        "field": field,
        "requirement": requirement,
        "scope": deepcopy(
            GLOBAL if scope is None else scope
        ),
    }


def conditional(field, dependency, scope=None,
                condition_scope=None):
    result = request(field, "conditional", scope)

    result["condition"] = {
        "field": dependency,
        "operator": "exists",
    }

    if condition_scope is not None:
        result["condition"]["scope"] = condition_scope

    return result


def fields(requests):
    return [item["field"] for item in requests]


# 1. Basic dependency ordering

def test_empty_requests():
    assert order_information_requests([]) == []


def test_independent_requests_preserve_order():
    requests = [
        request(INCOME),
        request(ASSETS),
        request(HOME),
    ]

    assert order_information_requests(requests) == requests


def test_required_dependency_first():
    requests = [
        conditional(DEBT, HOME),
        request(HOME),
    ]

    assert fields(
        order_information_requests(requests)
    ) == [HOME, DEBT]


def test_optional_dependency_first():
    requests = [
        conditional(DEBT, HOME),
        request(HOME, "optional"),
    ]

    ordered = order_information_requests(requests)

    assert fields(ordered) == [HOME, DEBT]
    assert ordered[0]["requirement"] == "optional"


def test_external_dependency_allowed():
    requests = [conditional(DEBT, HOME)]

    assert order_information_requests(requests) == requests


def test_shared_dependency_processed_once():
    requests = [
        conditional(DEBT, HOME),
        conditional(ASSETS, HOME),
        request(HOME),
    ]

    assert fields(
        order_information_requests(requests)
    ) == [HOME, DEBT, ASSETS]


# 2. Multiple dependency levels

def test_dependency_chain():
    requests = [
        conditional(PAYMENT, DEBT),
        conditional(DEBT, HOME),
        request(HOME),
    ]

    assert fields(
        order_information_requests(requests)
    ) == [HOME, DEBT, PAYMENT]


def test_long_dependency_chain():
    requests = [
        conditional(PAYMENT, DEBT),
        conditional(DEBT, ASSETS),
        conditional(ASSETS, INCOME),
        conditional(INCOME, HOME),
        request(HOME),
    ]

    assert fields(
        order_information_requests(requests)
    ) == [HOME, INCOME, ASSETS, DEBT, PAYMENT]


def test_dependency_alias_resolved():
    requests = [
        conditional(DEBT, "owns_home"),
        request(HOME),
    ]

    assert fields(
        order_information_requests(requests)
    ) == [HOME, DEBT]


# 3. Invalid dependencies

def test_self_reference_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            conditional(DEBT, DEBT),
        ])


def test_alias_self_reference_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            conditional(DEBT, "total_debt_krw"),
        ])


def test_two_field_cycle_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            conditional(DEBT, ASSETS),
            conditional(ASSETS, DEBT),
        ])


def test_three_field_cycle_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            conditional(DEBT, ASSETS),
            conditional(ASSETS, INCOME),
            conditional(INCOME, DEBT),
        ])


def test_cycle_with_independent_request_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            request(HOME),
            conditional(DEBT, ASSETS),
            conditional(ASSETS, DEBT),
        ])


def test_duplicate_request_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            request(INCOME),
            request(INCOME),
        ])


def test_duplicate_alias_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            request(INCOME),
            request("monthly_net_income_krw"),
        ])


# 4. Scope isolation

def test_same_field_different_scopes_allowed():
    requests = [
        request(INCOME),
        request(INCOME, scope={
            "scope_type": "scenario",
            "scope_id": "scenario-1",
        }),
    ]

    assert order_information_requests(requests) == requests


def test_condition_inherits_request_scope():
    scope = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    req = conditional(DEBT, HOME, scope)

    assert condition_key(req) == (
        HOME, "scenario", "scenario-1"
    )


def test_explicit_condition_scope():
    scope = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    req = conditional(
        DEBT, HOME, scope,
        condition_scope=GLOBAL,
    )

    assert condition_key(req) == (
        HOME, "global", None
    )


def test_cross_scope_dependency_order():
    scenario = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    requests = [
        conditional(
            DEBT, HOME, scenario,
            condition_scope=GLOBAL,
        ),
        request(HOME),
    ]

    assert fields(
        order_information_requests(requests)
    ) == [HOME, DEBT]


def test_other_scope_not_treated_as_dependency():
    scenario = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    requests = [
        conditional(DEBT, HOME, scenario),
        request(HOME),
    ]

    assert order_information_requests(requests) == requests


def test_same_field_cross_scope_not_self_reference():
    scenario = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    requests = [
        conditional(
            DEBT, DEBT, scenario,
            condition_scope=GLOBAL,
        ),
        request(DEBT),
    ]

    ordered = order_information_requests(requests)

    assert ordered[0]["scope"] == GLOBAL
    assert ordered[1]["scope"] == scenario


def test_cross_scope_cycle_rejected():
    scenario = {
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    }

    with pytest.raises(ProfileContractError):
        order_information_requests([
            conditional(
                DEBT, DEBT, scenario,
                condition_scope=GLOBAL,
            ),
            conditional(
                DEBT, DEBT, GLOBAL,
                condition_scope=scenario,
            ),
        ])


# 5. Input validation and safety

@pytest.mark.parametrize("invalid", [None, {}, "invalid", 1])
def test_invalid_request_container(invalid):
    with pytest.raises(ProfileContractError):
        order_information_requests(invalid)


def test_unknown_field_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            request("unknown_field"),
        ])


def test_missing_condition_rejected():
    with pytest.raises(ProfileContractError):
        order_information_requests([
            request(DEBT, "conditional"),
        ])


def test_inputs_not_modified():
    requests = [
        conditional(DEBT, HOME),
        request(HOME),
    ]

    original = deepcopy(requests)

    order_information_requests(requests)

    assert requests == original


def test_request_key_canonicalized():
    assert request_key(
        request("monthly_net_income_krw")
    ) == (INCOME, "global", None)


def test_nonconditional_has_no_dependency():
    assert condition_key(request(HOME)) is None


def test_validation_wrapper_accepts_valid_requests():
    assert validate_information_dependencies([
        conditional(DEBT, HOME),
        request(HOME),
    ]) is None


def test_validation_wrapper_rejects_cycle():
    with pytest.raises(ProfileContractError):
        validate_information_dependencies([
            conditional(DEBT, ASSETS),
            conditional(ASSETS, DEBT),
        ])
