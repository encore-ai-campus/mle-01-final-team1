import pytest

from agent.profile.contract_validation import (
    ProfileContractError,
    validate_condition,
)

from agent.profile.consistency_validation import (
    validate_prepare_context_consistency,
)


@pytest.fixture
def context_pair():
    scope = {"scope_type": "global"}

    request = {
        "operation": "prepare_context",
        "consultation_purpose": "Savings consultation",
        "information_requests": [
            {
                "field": "monthly_net_income_krw",
                "requirement": "required",
                "scope": scope.copy(),
            }
        ],
        "memory_policy": "none",
    }

    result = {
        "status": "ready",
        "resolved_information": [
            {
                "field": "monthly_net_income_krw",
                "scope": scope.copy(),
                "status": "available",
                "value": 2500000,
                "source": "profile_db",
            }
        ],
        "profile_updates": [],
        "missing_required_fields": [],
        "pending_questions": [],
        "memory": {
            "retrieval_status": "not_requested",
            "retrieved_memories": [],
        },
    }

    return request, result


def test_valid_consistency(context_pair):
    validate_prepare_context_consistency(*context_pair)


def test_missing_requested_result(context_pair):
    request, result = context_pair
    result["resolved_information"] = []

    with pytest.raises(ProfileContractError):
        validate_prepare_context_consistency(request, result)


def test_wrong_scope(context_pair):
    request, result = context_pair

    result["resolved_information"][0]["scope"] = {
        "scope_type": "task",
        "scope_id": "other_task",
    }

    with pytest.raises(ProfileContractError):
        validate_prepare_context_consistency(request, result)


def test_required_field_not_applicable(context_pair):
    request, result = context_pair
    item = result["resolved_information"][0]

    item["status"] = "not_applicable"
    item.pop("value")
    item.pop("source")

    with pytest.raises(ProfileContractError):
        validate_prepare_context_consistency(request, result)


@pytest.mark.parametrize(
    "status",
    ["missing", "failed", "declined", "not_loaded"],
)
def test_unreported_required_field(context_pair, status):
    request, result = context_pair
    item = result["resolved_information"][0]

    item["status"] = status
    item.pop("value")
    item.pop("source")

    with pytest.raises(ProfileContractError):
        validate_prepare_context_consistency(request, result)


def test_missing_optional_field(context_pair):
    request, result = context_pair

    request["information_requests"][0]["requirement"] = "optional"

    item = result["resolved_information"][0]
    item["status"] = "missing"
    item.pop("value")
    item.pop("source")

    validate_prepare_context_consistency(request, result)


def set_conditional(request, result, condition_value):
    item = request["information_requests"][0]

    item["requirement"] = "conditional"
    item["condition"] = {
        "field": "has_regular_income",
        "operator": "equals",
        "value": True,
    }

    observation = {
        "field": "has_regular_income",
        "scope": {"scope_type": "global"},
        "status": "available",
        "source": "profile_db",
        "value": condition_value,
    }

    if condition_value is None:
        observation["status"] = "missing"
        observation.pop("value")
        observation.pop("source")

    result["resolved_information"].append(observation)


def test_matched_condition(context_pair):
    request, result = context_pair
    set_conditional(request, result, True)

    validate_prepare_context_consistency(request, result)


def test_unmatched_condition(context_pair):
    request, result = context_pair
    set_conditional(request, result, False)

    item = result["resolved_information"][0]
    item["status"] = "not_applicable"
    item.pop("value")
    item.pop("source")

    validate_prepare_context_consistency(request, result)


def test_unmatched_condition_with_available_target(context_pair):
    request, result = context_pair
    set_conditional(request, result, False)

    with pytest.raises(ProfileContractError):
        validate_prepare_context_consistency(request, result)


def test_unknown_condition(context_pair):
    request, result = context_pair
    set_conditional(request, result, None)

    item = result["resolved_information"][0]
    item["status"] = "not_loaded"
    item.pop("value")
    item.pop("source")

    with pytest.raises(
        ProfileContractError,
        match="Unresolved condition cannot be ready",
    ):
        validate_prepare_context_consistency(request, result)


def test_unknown_condition_failed_allowed(context_pair):
    request, result = context_pair
    set_conditional(request, result, None)

    item = result["resolved_information"][0]
    item["status"] = "not_loaded"
    item.pop("value")
    item.pop("source")

    result["status"] = "failed"

    validate_prepare_context_consistency(request, result)


def test_unknown_condition_not_applicable(context_pair):
    request, result = context_pair
    set_conditional(request, result, None)

    item = result["resolved_information"][0]
    item["status"] = "not_applicable"
    item.pop("value")
    item.pop("source")

    with pytest.raises(ProfileContractError):
        validate_prepare_context_consistency(request, result)


def test_memory_policy_none(context_pair):
    request, result = context_pair
    result["memory"]["retrieval_status"] = "no_match"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_consistency(request, result)


def test_required_memory_not_attempted(context_pair):
    request, result = context_pair

    request["memory_policy"] = "required"
    request["memory_purpose"] = "Previous recommendation"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_consistency(request, result)


@pytest.mark.parametrize(
    "status",
    ["no_match", "failed", "access_denied"],
)
def test_required_memory_attempted(context_pair, status):
    request, result = context_pair

    request["memory_policy"] = "required"
    request["memory_purpose"] = "Previous recommendation"
    result["memory"]["retrieval_status"] = status

    validate_prepare_context_consistency(request, result)


@pytest.mark.parametrize(
    "value",
    [1, "true", None],
)
def test_invalid_condition_comparison_value(value):
    condition = {
        "field": "has_regular_income",
        "operator": "equals",
        "value": value,
    }

    with pytest.raises(ProfileContractError):
        validate_condition(condition)
