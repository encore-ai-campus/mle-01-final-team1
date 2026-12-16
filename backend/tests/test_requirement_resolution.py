from copy import deepcopy

import pytest

from agent.profile.requirement_resolution import (
    resolve_requirements,
)


INCOME = "financial_profile.monthly_net_income_krw"
ASSETS = "financial_profile.total_assets_krw"
DEBT = "financial_profile.total_debt_krw"
OWNS_HOME = "basic_profile.owns_home"

GLOBAL = {"scope_type": "global"}


def request(field=INCOME, requirement="required",
            condition=None, scope=None):
    result = {
        "field": field,
        "requirement": requirement,
        "scope": deepcopy(
            GLOBAL if scope is None else scope
        ),
    }

    if condition is not None:
        result["condition"] = condition

    return result


def observation(field=INCOME, value=None,
                status="available", source="profile_db",
                scope=None):
    result = {
        "field": field,
        "scope": deepcopy(
            GLOBAL if scope is None else scope
        ),
        "status": status,
    }

    if source is not None:
        result["source"] = source

    if status == "available":
        result["value"] = value

    return result


def conditional_request(operator="equals", value=True):
    condition = {
        "field": OWNS_HOME,
        "operator": operator,
    }

    if operator != "exists":
        condition["value"] = value

    return request(
        DEBT,
        requirement="conditional",
        condition=condition,
    )


# 1. Required information

@pytest.mark.parametrize("value", [0, 2500000, 3000000])
def test_required_information_available(value):
    result = resolve_requirements(
        [request()],
        [observation(value=value)],
    )

    assert result["missing_required_fields"] == []
    assert result["question_required_fields"] == []
    assert result["resolved_information"][0]["value"] == value


@pytest.mark.parametrize("status", ["missing", "ambiguous"])
def test_required_information_needs_question(status):
    req = request()

    result = resolve_requirements(
        [req],
        [observation(status=status)],
    )

    assert result["missing_required_fields"] == [req]
    assert result["question_required_fields"] == [req]
    assert result["unavailable_required_fields"] == []


@pytest.mark.parametrize("status", [
    "failed",
    "not_loaded",
    "declined",
])
def test_required_information_unavailable(status):
    req = request()

    result = resolve_requirements(
        [req],
        [observation(status=status)],
    )

    assert result["missing_required_fields"] == [req]
    assert result["question_required_fields"] == []
    assert result["unavailable_required_fields"] == [req]


@pytest.mark.parametrize("source", [
    "user_input",
    "current_consultation",
])
def test_invalid_user_information_needs_question(source):
    req = request()

    result = resolve_requirements(
        [req],
        [observation(status="invalid", source=source)],
    )

    assert result["question_required_fields"] == [req]


def test_invalid_database_information_not_asked():
    req = request()

    result = resolve_requirements(
        [req],
        [observation(status="invalid")],
    )

    assert result["question_required_fields"] == []
    assert result["unavailable_required_fields"] == [req]


def test_unloaded_required_information():
    req = request()

    result = resolve_requirements([req], [])

    assert result["resolved_information"][0]["status"] == (
        "not_loaded"
    )
    assert result["unavailable_required_fields"] == [req]


def test_required_not_applicable_is_unavailable():
    req = request()

    result = resolve_requirements(
        [req],
        [observation(status="not_applicable")],
    )

    assert result["resolved_information"][0]["status"] == (
        "not_loaded"
    )
    assert result["unavailable_required_fields"] == [req]


# 2. Optional information

@pytest.mark.parametrize("status", [
    "missing",
    "ambiguous",
    "invalid",
    "declined",
    "failed",
    "not_loaded",
    "not_applicable",
])
def test_optional_information_never_blocks(status):
    result = resolve_requirements(
        [request(requirement="optional")],
        [observation(status=status)],
    )

    assert result["missing_required_fields"] == []
    assert result["question_required_fields"] == []
    assert result["unavailable_required_fields"] == []


def test_optional_available_information_preserved():
    result = resolve_requirements(
        [request(requirement="optional")],
        [observation(value=3000000)],
    )

    assert result["resolved_information"][0]["value"] == (
        3000000
    )


# 3. Conditional information

def test_matched_condition_available():
    req = conditional_request()

    result = resolve_requirements(
        [req],
        [
            observation(OWNS_HOME, True),
            observation(DEBT, 10000000),
        ],
    )

    assert result["missing_required_fields"] == []
    assert result["unresolved_conditions"] == []
    assert result["resolved_information"][0]["value"] == (
        10000000
    )


def test_matched_condition_missing():
    req = conditional_request()

    result = resolve_requirements(
        [req],
        [
            observation(OWNS_HOME, True),
            observation(DEBT, status="missing"),
        ],
    )

    assert result["missing_required_fields"] == [req]
    assert result["question_required_fields"] == [req]


def test_matched_condition_database_failure():
    req = conditional_request()

    result = resolve_requirements(
        [req],
        [
            observation(OWNS_HOME, True),
            observation(DEBT, status="failed"),
        ],
    )

    assert result["unavailable_required_fields"] == [req]
    assert result["question_required_fields"] == []


@pytest.mark.parametrize("status", [
    "available",
    "missing",
    "failed",
    "not_loaded",
])
def test_unmatched_condition_not_applicable(status):
    result = resolve_requirements(
        [conditional_request()],
        [
            observation(OWNS_HOME, False),
            observation(DEBT, 10000000, status=status),
        ],
    )

    assert result["resolved_information"][0]["status"] == (
        "not_applicable"
    )
    assert result["missing_required_fields"] == []
    assert result["question_required_fields"] == []


@pytest.mark.parametrize("status", [
    "missing",
    "failed",
    "not_loaded",
    "declined",
    "ambiguous",
    "invalid",
])
def test_unknown_condition(status):
    req = conditional_request()

    result = resolve_requirements(
        [req],
        [observation(OWNS_HOME, status=status)],
    )

    assert result["unresolved_conditions"] == [req]
    assert result["question_required_fields"] == []
    assert result["missing_required_fields"] == []
    assert result["resolved_information"][0]["reason"] == (
        "condition_unresolved"
    )


def test_condition_observation_not_loaded():
    req = conditional_request()

    result = resolve_requirements([req], [])

    assert result["unresolved_conditions"] == [req]


def test_condition_dependency_preserved():
    result = resolve_requirements(
        [conditional_request()],
        [
            observation(OWNS_HOME, True),
            observation(DEBT, 10000000),
        ],
    )

    assert {
        item["field"]
        for item in result["resolved_information"]
    } == {OWNS_HOME, DEBT}


def test_exists_condition_with_false_value():
    result = resolve_requirements(
        [conditional_request(operator="exists")],
        [
            observation(OWNS_HOME, False),
            observation(DEBT, status="missing"),
        ],
    )

    assert len(result["question_required_fields"]) == 1


def test_exists_condition_missing():
    result = resolve_requirements(
        [conditional_request(operator="exists")],
        [observation(OWNS_HOME, status="missing")],
    )

    assert result["resolved_information"][0]["status"] == (
        "not_applicable"
    )


def test_not_equals_condition():
    result = resolve_requirements(
        [conditional_request(
            operator="not_equals",
            value=True,
        )],
        [
            observation(OWNS_HOME, False),
            observation(DEBT, status="missing"),
        ],
    )

    assert len(result["question_required_fields"]) == 1


# 4. Multiple requirements and information priority

def test_mixed_required_and_optional():
    income = request()
    assets = request(ASSETS, requirement="optional")

    result = resolve_requirements(
        [income, assets],
        [
            observation(status="missing"),
            observation(ASSETS, status="missing"),
        ],
    )

    assert result["missing_required_fields"] == [income]
    assert result["question_required_fields"] == [income]


def test_latest_user_information_used():
    result = resolve_requirements(
        [request()],
        [
            observation(value=2500000),
            observation(value=3000000, source="user_input"),
        ],
    )

    assert result["resolved_information"][0]["value"] == (
        3000000
    )


def test_conflicting_information_requires_question():
    result = resolve_requirements(
        [request()],
        [
            observation(value=2500000, source="user_input"),
            observation(value=3000000, source="user_input"),
        ],
    )

    assert len(result["question_required_fields"]) == 1


def test_declined_information_not_asked_again():
    result = resolve_requirements(
        [request()],
        [
            observation(value=2500000),
            observation(
                status="declined",
                source="current_consultation",
            ),
        ],
    )

    assert result["question_required_fields"] == []
    assert len(result["unavailable_required_fields"]) == 1


# 5. Scope isolation

def test_other_scenario_information_not_reused():
    req = request(scope={
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    })

    result = resolve_requirements(
        [req],
        [
            observation(
                value=3000000,
                source="temporary_scenario",
                scope={
                    "scope_type": "scenario",
                    "scope_id": "scenario-2",
                },
            ),
        ],
    )

    assert result["resolved_information"][0]["status"] == (
        "not_loaded"
    )


def test_global_information_not_implicitly_projected():
    req = request(scope={
        "scope_type": "scenario",
        "scope_id": "scenario-1",
    })

    result = resolve_requirements(
        [req],
        [observation(value=3000000)],
    )

    assert result["resolved_information"][0]["status"] == (
        "not_loaded"
    )


# 6. Input safety

def test_empty_requirements():
    result = resolve_requirements([], [])

    assert all(not items for items in result.values())


def test_duplicate_requirements():
    with pytest.raises(ValueError):
        resolve_requirements(
            [request(), request()],
            [],
        )


@pytest.mark.parametrize("invalid", [None, {}, "invalid", 1])
def test_invalid_request_container(invalid):
    with pytest.raises(ValueError):
        resolve_requirements(invalid, [])


def test_inputs_not_modified():
    requests = [conditional_request()]

    observations = [
        observation(OWNS_HOME, True),
        observation(DEBT, status="missing"),
    ]

    original_requests = deepcopy(requests)
    original_observations = deepcopy(observations)

    resolve_requirements(requests, observations)

    assert requests == original_requests
    assert observations == original_observations
