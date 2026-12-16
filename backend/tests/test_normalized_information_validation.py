import pytest

from agent.profile.extraction_validation import (
    validate_normalized_information,
    ExtractionContractError,
)


def make_result(**overrides):
    result = {
        "field": "basic_profile.age",
        "status": "extracted",
        "value": 26,
        "quote": "26살",
        "method": "rule",
        "subject": "self",
        "context": "actual",
        "assertion": "statement",
        "turn_id": "turn-001",
    }

    result.update(overrides)
    return result


def validate(result):
    validate_normalized_information(
        result,
        user_text="저는 26살입니다.",
        turn_id="turn-001",
    )


def test_valid_result():
    validate(make_result())


@pytest.mark.parametrize(
    "status",
    ["ambiguous", "invalid", "conflict"],
)
def test_valid_unresolved_result(status):
    result = make_result(
        status=status,
        reason="unresolved_value",
    )
    result.pop("value")

    validate(result)


@pytest.mark.parametrize(
    "overrides",
    [
        {"field": "age"},
        {"field": "unknown_field"},
        {"status": "unknown"},
        {"value": None},
        {"value": 150},
        {"value": True},
        {"value": "26"},
        {"quote": ""},
        {"quote": "28살"},
        {"method": "unknown"},
        {"subject": "invalid"},
        {"context": "invalid"},
        {"assertion": "invalid"},
        {"turn_id": "wrong-turn"},
        {"reason": "unexpected_reason"},
        {"raw_value": 26},
        {"user_id": "unexpected-user"},
        {"scope": {"scope_type": "scenario"}},
    ],
)
def test_invalid_result(overrides):
    with pytest.raises(ValueError):
        validate(make_result(**overrides))


@pytest.mark.parametrize(
    "field",
    [
        "field",
        "status",
        "value",
        "quote",
        "method",
        "subject",
        "context",
        "assertion",
        "turn_id",
    ],
)
def test_missing_required_field(field):
    result = make_result()
    result.pop(field)

    with pytest.raises(ValueError):
        validate(result)


@pytest.mark.parametrize(
    "status",
    ["ambiguous", "invalid", "conflict"],
)
def test_unresolved_cannot_contain_value(status):
    result = make_result(
        status=status,
        reason="unresolved_value",
    )

    with pytest.raises(ValueError):
        validate(result)


@pytest.mark.parametrize(
    "status",
    ["ambiguous", "invalid", "conflict"],
)
def test_unresolved_requires_reason(status):
    result = make_result(status=status)
    result.pop("value")

    with pytest.raises(ValueError):
        validate(result)


def test_empty_reason():
    result = make_result(
        status="invalid",
        reason="",
    )
    result.pop("value")

    with pytest.raises(ValueError):
        validate(result)


def test_valid_global_scope():
    validate(
        make_result(
            scope={"scope_type": "global"}
        )
    )


def test_valid_scenario_scope():
    validate(
        make_result(
            scope={
                "scope_type": "scenario",
                "scope_id": "scenario-001",
            }
        )
    )


def test_other_subject_is_valid():
    validate(make_result(subject="other"))


def test_hypothetical_context_is_valid():
    validate(make_result(context="hypothetical"))


def test_unknown_classification_is_valid():
    validate(
        make_result(
            subject="unknown",
            context="unknown",
            assertion="unknown",
        )
    )
