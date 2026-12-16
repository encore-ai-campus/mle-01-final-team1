from copy import deepcopy

import pytest

from agent.profile.contract_validation import (
    ProfileContractError,
    validate_prepare_context_request,
    validate_record_memory_request,
)


@pytest.fixture
def prepare_request():
    return {
        "operation": "prepare_context",
        "consultation_purpose": "Savings consultation",
        "information_requests": [
            {
                "field": "term_months",
                "requirement": "required",
                "scope": {
                    "scope_type": "task",
                    "scope_id": "savings_task",
                },
            }
        ],
        "memory_policy": "none",
    }


@pytest.fixture
def memory_request():
    return {
        "operation": "record_memory",
        "event_id": "event_001",
        "consultation_id": "consultation_001",
        "turn_id": "turn_001",
        "event_type": "consultation_completed",
        "response_status": "completed",
        "final_advice": {"summary": "Savings recommendation"},
    }


def test_valid_prepare_request(prepare_request):
    validate_prepare_context_request(prepare_request)


def test_invalid_operation(prepare_request):
    prepare_request["operation"] = "invalid"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_invalid_requirement(prepare_request):
    prepare_request["information_requests"][0][
        "requirement"
    ] = "invalid"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_duplicate_field_and_scope(prepare_request):
    requests = prepare_request["information_requests"]
    requests.append(deepcopy(requests[0]))

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_same_field_different_scope(prepare_request):
    requests = prepare_request["information_requests"]

    second = deepcopy(requests[0])
    second["scope"]["scope_id"] = "loan_task"
    requests.append(second)

    validate_prepare_context_request(prepare_request)


def test_missing_scope_id(prepare_request):
    del prepare_request["information_requests"][0][
        "scope"
    ]["scope_id"]

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_conditional_without_condition(prepare_request):
    prepare_request["information_requests"][0][
        "requirement"
    ] = "conditional"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_valid_conditional_request(prepare_request):
    item = prepare_request["information_requests"][0]

    item["requirement"] = "conditional"
    item["condition"] = {
        "field": "basic_profile.has_regular_income",
        "operator": "equals",
        "value": True,
    }

    validate_prepare_context_request(prepare_request)


def test_invalid_condition_operator(prepare_request):
    item = prepare_request["information_requests"][0]

    item["requirement"] = "conditional"
    item["condition"] = {
        "field": "has_existing_loan",
        "operator": "execute",
        "value": True,
    }

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


@pytest.mark.parametrize(
    "policy",
    ["if_relevant", "required"],
)
def test_valid_memory_policy(prepare_request, policy):
    prepare_request["memory_policy"] = policy
    prepare_request["memory_purpose"] = "Previous advice"

    validate_prepare_context_request(prepare_request)


def test_invalid_memory_policy(prepare_request):
    prepare_request["memory_policy"] = "always"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_missing_memory_purpose(prepare_request):
    prepare_request["memory_policy"] = "required"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_request_not_modified(prepare_request):
    original = deepcopy(prepare_request)

    validate_prepare_context_request(prepare_request)

    assert prepare_request == original


def test_valid_record_memory(memory_request):
    validate_record_memory_request(memory_request)


def test_missing_event_id(memory_request):
    del memory_request["event_id"]

    with pytest.raises(ProfileContractError):
        validate_record_memory_request(memory_request)


def test_invalid_completed_status(memory_request):
    memory_request["response_status"] = "waiting_for_user"

    with pytest.raises(ProfileContractError):
        validate_record_memory_request(memory_request)


def test_missing_final_advice(memory_request):
    del memory_request["final_advice"]

    with pytest.raises(ProfileContractError):
        validate_record_memory_request(memory_request)


def test_valid_user_decision(memory_request):
    memory_request["event_type"] = "user_decision"
    memory_request["user_decision"] = {
        "decision": "considering_product",
    }

    validate_record_memory_request(memory_request)


def test_missing_user_decision(memory_request):
    memory_request["event_type"] = "user_decision"

    with pytest.raises(ProfileContractError):
        validate_record_memory_request(memory_request)


def test_reject_client_user_id(prepare_request):
    prepare_request["user_id"] = "another_user"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)

def test_unknown_information_field(prepare_request):
    prepare_request["information_requests"][0]["field"] = (
        "unknown_field"
    )

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_duplicate_profile_alias(prepare_request):
    prepare_request["information_requests"] = [
        {
            "field": "monthly_net_income_krw",
            "requirement": "required",
            "scope": {"scope_type": "global"},
        },
        {
            "field": "financial_profile.monthly_net_income_krw",
            "requirement": "required",
            "scope": {"scope_type": "global"},
        },
    ]

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_unknown_condition_field(prepare_request):
    item = prepare_request["information_requests"][0]

    item["requirement"] = "conditional"
    item["condition"] = {
        "field": "unknown_field",
        "operator": "equals",
        "value": True,
    }

    with pytest.raises(ProfileContractError):
        validate_prepare_context_request(prepare_request)


def test_valid_optional_profile_field(prepare_request):
    prepare_request["information_requests"].append(
        {
            "field": "monthly_living_expenses_krw",
            "requirement": "optional",
            "scope": {"scope_type": "global"},
        }
    )

    validate_prepare_context_request(prepare_request)


def test_valid_profile_alias(prepare_request):
    prepare_request["information_requests"] = [
        {
            "field": "monthly_net_income_krw",
            "requirement": "required",
            "scope": {"scope_type": "global"},
        }
    ]

    validate_prepare_context_request(prepare_request)