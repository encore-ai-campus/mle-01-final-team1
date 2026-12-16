import pytest

from agent.profile.contract_validation import (
    ProfileContractError,
)

from agent.profile.result_validation import (
    validate_prepare_context_result,
)


@pytest.fixture
def context_result():
    return {
        "status": "ready",
        "resolved_information": [
            {
                "field": "term_months",
                "scope": {
                    "scope_type": "consultation",
                    "scope_id": "consultation_001",
                },
                "status": "available",
                "value": 24,
                "source": "user_input",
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


def set_missing(result, requirement="required"):
    item = result["resolved_information"][0]

    item["status"] = "missing"
    item.pop("value")
    item.pop("source")

    result["missing_required_fields"] = [
        {
            "field": item["field"],
            "scope": item["scope"].copy(),
            "requirement": requirement,
        }
    ]


def set_waiting(result):
    set_missing(result)

    result["status"] = "waiting_for_user"

    result["pending_questions"] = [
        {
            "field": "term_months",
            "scope": {
                "scope_type": "consultation",
                "scope_id": "consultation_001",
            },
            "question": "몇 개월 동안 저축할 계획인가요?",
        }
    ]


def test_valid_ready_context(context_result):
    validate_prepare_context_result(context_result)


def test_available_without_value(context_result):
    context_result["resolved_information"][0].pop("value")

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_available_without_source(context_result):
    context_result["resolved_information"][0].pop("source")

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_invalid_information_value(context_result):
    context_result["resolved_information"][0]["value"] = -24

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_missing_information_with_value(context_result):
    context_result["resolved_information"][0]["status"] = "missing"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


@pytest.mark.parametrize(
    "field, value",
    [
        ("monthly_debt_payment_krw", 0),
        ("owns_home", False),
        ("financial_profile.liabilities", []),
    ],
)
def test_valid_available_information(context_result, field, value):
    context_result["resolved_information"][0].update(
        {
            "field": field,
            "value": value,
            "source": "profile_db",
            "scope": {"scope_type": "global"},
        }
    )

    validate_prepare_context_result(context_result)


def test_ready_with_missing_required(context_result):
    set_missing(context_result)

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_ready_with_missing_optional(context_result):
    context_result["resolved_information"].append(
        {
            "field": "monthly_living_expenses_krw",
            "scope": {"scope_type": "global"},
            "status": "missing",
        }
    )

    validate_prepare_context_result(context_result)


def test_optional_marked_as_required(context_result):
    set_missing(context_result, requirement="optional")

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_valid_waiting_context(context_result):
    set_waiting(context_result)

    validate_prepare_context_result(context_result)


def test_waiting_without_question(context_result):
    set_waiting(context_result)
    context_result["pending_questions"] = []

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_question_for_unrequested_field(context_result):
    set_waiting(context_result)

    context_result["pending_questions"][0]["field"] = (
        "monthly_living_expenses_krw"
    )

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_repeated_declined_question(context_result):
    set_waiting(context_result)

    context_result["resolved_information"][0]["status"] = "declined"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_valid_profile_update(context_result):
    context_result["profile_updates"] = [
        {
            "field": "monthly_net_income_krw",
            "status": "updated",
            "previous_value": 2500000,
            "value": 3000000,
        }
    ]

    validate_prepare_context_result(context_result)


def test_profile_update_without_value(context_result):
    context_result["profile_updates"] = [
        {
            "field": "monthly_net_income_krw",
            "status": "saved",
        }
    ]

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


@pytest.mark.parametrize("field", ["term_months", "age"])
def test_non_profile_field_save(context_result, field):
    context_result["profile_updates"] = [
        {
            "field": field,
            "status": "saved",
            "value": 24,
        }
    ]

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_update_without_changed_value(context_result):
    context_result["profile_updates"] = [
        {
            "field": "monthly_net_income_krw",
            "status": "updated",
            "previous_value": 2500000,
            "value": 2500000,
        }
    ]

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_profile_save_failure_does_not_block(context_result):
    context_result["profile_updates"] = [
        {
            "field": "monthly_net_income_krw",
            "status": "failed",
            "reason": "DB connection failed",
        }
    ]

    validate_prepare_context_result(context_result)


def test_valid_memory_found(context_result):
    context_result["memory"] = {
        "retrieval_status": "found",
        "retrieved_memories": [
            {
                "memory_id": "memory_001",
                "memory_type": "consultation_summary",
                "content": "24개월 적금 상담 진행",
                "source_ref": "consultation_001",
                "similarity_score": 0.85,
            }
        ],
    }

    validate_prepare_context_result(context_result)


def test_memory_found_without_items(context_result):
    context_result["memory"]["retrieval_status"] = "found"

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)


def test_memory_failure_does_not_block(context_result):
    context_result["memory"]["retrieval_status"] = "failed"

    validate_prepare_context_result(context_result)


def test_duplicate_resolved_information(context_result):
    item = context_result["resolved_information"][0]

    context_result["resolved_information"].append(item.copy())

    with pytest.raises(ProfileContractError):
        validate_prepare_context_result(context_result)