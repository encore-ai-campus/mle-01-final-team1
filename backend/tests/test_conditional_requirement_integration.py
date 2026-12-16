import pytest

from agent.profile.requirement_resolution import (
    resolve_requirements,
)
from agent.profile.information_questions import (
    build_information_questions,
)
from agent.profile.contract_validation import (
    ProfileContractError,
    validate_prepare_context_request,
)


HOME = "basic_profile.owns_home"
DEBT = "financial_profile.total_debt_krw"
PAYMENT = "financial_profile.monthly_debt_payment_krw"

GLOBAL = {"scope_type": "global"}


def request(field, requirement="required"):
    return {
        "field": field,
        "requirement": requirement,
        "scope": dict(GLOBAL),
    }


def conditional(field, dependency, value):
    result = request(field, "conditional")
    result["condition"] = {
        "field": dependency,
        "operator": "equals",
        "value": value,
    }
    return result


def observation(field, value=None, status="available"):
    result = {
        "field": field,
        "scope": dict(GLOBAL),
        "status": status,
        "source": "profile_db",
    }

    if status == "available":
        result["value"] = value

    return result


def chain():
    return [
        conditional(PAYMENT, DEBT, 10000000),
        conditional(DEBT, HOME, True),
        request(HOME),
    ]


def resolved_map(result):
    return {
        item["field"]: item
        for item in result["resolved_information"]
    }


def questions(result):
    return build_information_questions(
        result["question_required_fields"],
        result["resolved_information"],
    )


def test_first_dependency_missing():
    result = resolve_requirements(
        chain(),
        [observation(HOME, status="missing")],
    )

    assert len(questions(result)) == 1
    assert questions(result)[0]["field"] == HOME
    assert len(result["unresolved_conditions"]) == 2


def test_second_dependency_missing():
    result = resolve_requirements(
        chain(),
        [
            observation(HOME, True),
            observation(DEBT, status="missing"),
        ],
    )

    assert len(questions(result)) == 1
    assert questions(result)[0]["field"] == DEBT
    assert len(result["unresolved_conditions"]) == 1


def test_last_dependency_missing():
    result = resolve_requirements(
        chain(),
        [
            observation(HOME, True),
            observation(DEBT, 10000000),
            observation(PAYMENT, status="missing"),
        ],
    )

    assert len(questions(result)) == 1
    assert questions(result)[0]["field"] == PAYMENT
    assert result["unresolved_conditions"] == []


def test_all_dependencies_satisfied():
    result = resolve_requirements(
        chain(),
        [
            observation(HOME, True),
            observation(DEBT, 10000000),
            observation(PAYMENT, 300000),
        ],
    )

    assert questions(result) == []
    assert result["missing_required_fields"] == []
    assert result["unresolved_conditions"] == []


def test_inactive_dependency_does_not_use_raw_value():
    result = resolve_requirements(
        chain(),
        [
            observation(HOME, False),
            observation(DEBT, 10000000),
            observation(PAYMENT, 300000),
        ],
    )

    resolved = resolved_map(result)

    assert resolved[DEBT]["status"] == "not_applicable"
    assert resolved[PAYMENT]["status"] == "not_applicable"
    assert result["unresolved_conditions"] == []
    assert result["missing_required_fields"] == []
    assert questions(result) == []


def test_unknown_dependency_does_not_use_raw_value():
    result = resolve_requirements(
        chain(),
        [
            observation(HOME, status="missing"),
            observation(DEBT, 10000000),
            observation(PAYMENT, 300000),
        ],
    )

    resolved = resolved_map(result)

    assert resolved[DEBT]["status"] == "not_loaded"
    assert resolved[PAYMENT]["status"] == "not_loaded"
    assert questions(result)[0]["field"] == HOME


@pytest.mark.parametrize("status", [
    "failed",
    "declined",
    "not_loaded",
])
def test_unavailable_dependency_not_asked(status):
    result = resolve_requirements(
        chain(),
        [observation(HOME, status=status)],
    )

    assert questions(result) == []
    assert len(result["unavailable_required_fields"]) == 1
    assert len(result["unresolved_conditions"]) == 2


def test_optional_dependency_not_promoted():
    result = resolve_requirements(
        [
            conditional(DEBT, HOME, True),
            request(HOME, "optional"),
        ],
        [observation(HOME, status="missing")],
    )

    assert questions(result) == []
    assert result["missing_required_fields"] == []
    assert len(result["unresolved_conditions"]) == 1


def test_external_dependency_available():
    result = resolve_requirements(
        [conditional(DEBT, HOME, True)],
        [
            observation(HOME, True),
            observation(DEBT, status="missing"),
        ],
    )

    assert len(questions(result)) == 1
    assert questions(result)[0]["field"] == DEBT


def test_external_dependency_missing():
    result = resolve_requirements(
        [conditional(DEBT, HOME, True)],
        [observation(HOME, status="missing")],
    )

    assert questions(result) == []
    assert len(result["unresolved_conditions"]) == 1


def test_cycle_rejected_by_resolution():
    with pytest.raises(ProfileContractError):
        resolve_requirements(
            [
                conditional(DEBT, PAYMENT, 300000),
                conditional(PAYMENT, DEBT, 10000000),
            ],
            [],
        )


def test_cycle_rejected_by_prepare_contract():
    with pytest.raises(ProfileContractError):
        validate_prepare_context_request({
            "operation": "prepare_context",
            "consultation_purpose": "debt_consultation",
            "information_requests": [
                conditional(DEBT, PAYMENT, 300000),
                conditional(PAYMENT, DEBT, 10000000),
            ],
            "memory_policy": "none",
        })


def test_valid_prepare_contract():
    validate_prepare_context_request({
        "operation": "prepare_context",
        "consultation_purpose": "debt_consultation",
        "information_requests": chain(),
        "memory_policy": "none",
    })

