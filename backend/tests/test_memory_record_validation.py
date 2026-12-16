import pytest

from agent.memory.memory_record_validation import (
    validate_memory_owner,
    validate_memory_record,
    validate_memory_batch,
)


def record(memory_type="consultation_summary"):
    return {
        "memory_type": memory_type,
        "consultation_id": "consultation_01",
        "event_id": "event_01",
        "content": "저축 상담 결과",
        "source_ref": "advice_01",
        "target_ref": None,
        "metadata": {
            "origin": "finpath_consultation_memory_v1",
            "turn_id": "turn_01",
        },
    }


def test_valid_owner():
    assert validate_memory_owner(
        "12345678-1234-1234-1234-123456789012"
    )


@pytest.mark.parametrize("owner", [
    None,
    "",
    "invalid",
    123,
])
def test_invalid_owner(owner):
    assert not validate_memory_owner(owner)


@pytest.mark.parametrize("memory_type", [
    "consultation_summary",
    "recommendation",
    "user_decision",
])
def test_valid_record(memory_type):
    validate_memory_record(record(memory_type))


@pytest.mark.parametrize("field,value", [
    ("memory_type", "user_preference"),
    ("consultation_id", ""),
    ("event_id", None),
    ("content", ""),
    ("source_ref", ""),
    ("target_ref", 123),
    ("metadata", []),
    ("content", "a" * 32001),
])
def test_invalid_record(field, value):
    data = record()
    data[field] = value

    with pytest.raises(ValueError):
        validate_memory_record(data)


def test_missing_field():
    data = record()
    del data["event_id"]

    with pytest.raises(ValueError):
        validate_memory_record(data)


def test_unexpected_owner_field():
    data = record()
    data["user_id"] = "another_user"

    with pytest.raises(ValueError):
        validate_memory_record(data)


def test_invalid_origin():
    data = record()
    data["metadata"]["origin"] = "other_origin"

    with pytest.raises(ValueError):
        validate_memory_record(data)


def test_missing_turn_id():
    data = record()
    del data["metadata"]["turn_id"]

    with pytest.raises(ValueError):
        validate_memory_record(data)


def test_non_json_metadata():
    data = record()
    data["metadata"]["value"] = object()

    with pytest.raises(ValueError):
        validate_memory_record(data)


def test_non_finite_metadata():
    data = record()
    data["metadata"]["value"] = float("nan")

    with pytest.raises(ValueError):
        validate_memory_record(data)


def test_oversized_metadata():
    data = record()
    data["metadata"]["value"] = "a" * 128001

    with pytest.raises(ValueError):
        validate_memory_record(data)


def test_valid_batch():
    validate_memory_batch([
        record(),
        record("recommendation"),
        record("user_decision"),
    ])


def test_empty_batch():
    validate_memory_batch([])


def test_invalid_batch():
    with pytest.raises(ValueError):
        validate_memory_batch({})


def test_duplicate_type():
    with pytest.raises(ValueError):
        validate_memory_batch([
            record(),
            record(),
        ])


@pytest.mark.parametrize("field", [
    "consultation_id",
    "event_id",
])
def test_mixed_batch(field):
    other = record("recommendation")
    other[field] = "different"

    with pytest.raises(ValueError):
        validate_memory_batch([record(), other])


def test_mixed_turn():
    other = record("recommendation")
    other["metadata"]["turn_id"] = "turn_02"

    with pytest.raises(ValueError):
        validate_memory_batch([record(), other])


def test_too_many_records():
    with pytest.raises(ValueError):
        validate_memory_batch([record()] * 4)
