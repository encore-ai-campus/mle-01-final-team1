import pytest

from agent.profile.contract_validation import (
    ProfileContractError,
)

from agent.profile.result_validation import (
    validate_record_memory_result,
    validate_memory_record_result,
)


def make_record(
    status,
    memory_type="consultation_summary",
    memory_id="memory_001",
):
    result = {
        "memory_type": memory_type,
        "status": status,
    }

    if status in ("inserted", "updated", "duplicate"):
        result["memory_id"] = memory_id

    return result


@pytest.mark.parametrize(
    "status",
    ["inserted", "updated", "duplicate", "skipped", "failed"],
)
def test_valid_memory_record(status):
    validate_memory_record_result(
        make_record(status)
    )


@pytest.mark.parametrize(
    "memory_type",
    [
        "consultation_summary",
        "recommendation",
        "user_decision",
    ],
)
def test_valid_memory_type(memory_type):
    validate_memory_record_result(
        make_record("inserted", memory_type)
    )


def test_invalid_memory_type():
    with pytest.raises(ProfileContractError):
        validate_memory_record_result(
            make_record("inserted", "user_preference")
        )


@pytest.mark.parametrize(
    "memory_type",
    ["recommendation", "user_decision"],
)
def test_history_cannot_be_updated(memory_type):
    with pytest.raises(ProfileContractError):
        validate_memory_record_result(
            make_record("updated", memory_type)
        )


@pytest.mark.parametrize(
    "status",
    ["inserted", "updated", "duplicate"],
)
def test_missing_memory_id(status):
    record = make_record(status)
    record.pop("memory_id")

    with pytest.raises(ProfileContractError):
        validate_memory_record_result(record)


@pytest.mark.parametrize(
    "status",
    ["skipped", "failed"],
)
def test_unsuccessful_record_with_id(status):
    record = make_record(status)
    record["memory_id"] = "memory_001"

    with pytest.raises(ProfileContractError):
        validate_memory_record_result(record)


@pytest.mark.parametrize(
    "overall, statuses",
    [
        ("saved", ["inserted"]),
        ("saved", ["updated"]),
        ("saved", ["inserted", "duplicate"]),
        ("saved", ["inserted", "skipped"]),
        ("partial", ["inserted", "failed"]),
        ("partial", ["duplicate", "failed"]),
        ("failed", ["failed"]),
        ("duplicate", ["duplicate"]),
        ("duplicate", ["duplicate", "skipped"]),
        ("skipped", ["skipped"]),
        ("skipped", []),
        ("access_denied", []),
    ],
)
def test_valid_record_memory_result(overall, statuses):
    records = [
        make_record(
            status,
            memory_id=f"memory_{index}",
        )
        for index, status in enumerate(statuses)
    ]

    validate_record_memory_result(
        {
            "status": overall,
            "saved_memories": records,
        }
    )


@pytest.mark.parametrize(
    "overall, statuses",
    [
        ("saved", []),
        ("saved", ["failed"]),
        ("saved", ["inserted", "failed"]),
        ("partial", ["inserted"]),
        ("failed", ["inserted"]),
        ("duplicate", ["inserted"]),
        ("skipped", ["inserted"]),
        ("access_denied", ["inserted"]),
    ],
)
def test_inconsistent_record_memory_result(
    overall,
    statuses,
):
    records = [
        make_record(
            status,
            memory_id=f"memory_{index}",
        )
        for index, status in enumerate(statuses)
    ]

    with pytest.raises(ProfileContractError):
        validate_record_memory_result(
            {
                "status": overall,
                "saved_memories": records,
            }
        )


def test_duplicate_memory_record_id():
    record = make_record("inserted")

    with pytest.raises(ProfileContractError):
        validate_record_memory_result(
            {
                "status": "saved",
                "saved_memories": [
                    record,
                    record.copy(),
                ],
            }
        )