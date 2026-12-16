from copy import deepcopy

import pytest

from agent.profile.context_classification_validation import (
    validate_classification_request,
    validate_classification_response,
)


@pytest.fixture
def valid_request():
    return {
        "user_text": "저는 26살이고 친구는 28살입니다.",
        "candidates": [
            {
                "candidate_id": "c1",
                "field": "age",
                "raw_value": 26,
                "quote": "26살",
            },
            {
                "candidate_id": "c2",
                "field": "age",
                "raw_value": 28,
                "quote": "28살",
            },
        ],
    }


@pytest.fixture
def valid_response():
    return {
        "classifications": [
            {
                "candidate_id": "c1",
                "subject": "self",
                "context": "actual",
                "assertion": "statement",
            },
            {
                "candidate_id": "c2",
                "subject": "other",
                "context": "actual",
                "assertion": "statement",
            },
        ],
    }


# 1. 정상 요청 및 응답


def test_valid_request(valid_request):
    validate_classification_request(valid_request)


def test_valid_response(valid_request, valid_response):
    validate_classification_response(
        valid_response,
        valid_request,
    )


def test_response_order_can_change(valid_request, valid_response):
    valid_response["classifications"].reverse()

    validate_classification_response(
        valid_response,
        valid_request,
    )


def test_empty_candidates():
    request = {
        "user_text": "안녕하세요.",
        "candidates": [],
    }

    response = {
        "classifications": [],
    }

    validate_classification_request(request)
    validate_classification_response(response, request)


# 2. 잘못된 요청 검증


@pytest.mark.parametrize("value", ["", " ", None, 123])
def test_invalid_user_text(valid_request, value):
    valid_request["user_text"] = value

    with pytest.raises(ValueError):
        validate_classification_request(valid_request)


@pytest.mark.parametrize("value", [None, {}, "invalid"])
def test_invalid_candidates(valid_request, value):
    valid_request["candidates"] = value

    with pytest.raises(ValueError):
        validate_classification_request(valid_request)


def test_duplicate_candidate_id(valid_request):
    valid_request["candidates"][1]["candidate_id"] = "c1"

    with pytest.raises(ValueError):
        validate_classification_request(valid_request)


def test_invalid_candidate_field(valid_request):
    valid_request["candidates"][0]["field"] = "unknown_field"

    with pytest.raises(ValueError):
        validate_classification_request(valid_request)


def test_quote_not_in_user_text(valid_request):
    valid_request["candidates"][0]["quote"] = "30살"

    with pytest.raises(ValueError):
        validate_classification_request(valid_request)


@pytest.mark.parametrize("value", [None, "", " "])
def test_invalid_raw_value(valid_request, value):
    valid_request["candidates"][0]["raw_value"] = value

    with pytest.raises(ValueError):
        validate_classification_request(valid_request)


def test_extra_candidate_field(valid_request):
    valid_request["candidates"][0]["unexpected"] = True

    with pytest.raises(ValueError):
        validate_classification_request(valid_request)


# 3. 잘못된 LLM 응답 검증


def test_unknown_candidate_id(valid_request, valid_response):
    valid_response["classifications"][0]["candidate_id"] = "c99"

    with pytest.raises(ValueError):
        validate_classification_response(
            valid_response,
            valid_request,
        )


def test_duplicate_classification(valid_request, valid_response):
    valid_response["classifications"].append(
        deepcopy(valid_response["classifications"][0])
    )

    with pytest.raises(ValueError):
        validate_classification_response(
            valid_response,
            valid_request,
        )


def test_missing_classification(valid_request, valid_response):
    valid_response["classifications"].pop()

    with pytest.raises(ValueError):
        validate_classification_response(
            valid_response,
            valid_request,
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("subject", "invalid"),
        ("subject", None),
        ("subject", []),
        ("context", "invalid"),
        ("context", None),
        ("context", {}),
        ("assertion", "invalid"),
        ("assertion", None),
        ("assertion", 123),
    ],
)
def test_invalid_classification_value(
    valid_request,
    valid_response,
    field,
    value,
):
    valid_response["classifications"][0][field] = value

    with pytest.raises(ValueError):
        validate_classification_response(
            valid_response,
            valid_request,
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("raw_value", 30),
        ("field", "basic_profile.birth_date"),
        ("quote", "30살"),
        ("save_to_db", True),
        ("scope", {"scope_type": "global"}),
    ],
)
def test_llm_cannot_modify_candidate(
    valid_request,
    valid_response,
    field,
    value,
):
    valid_response["classifications"][0][field] = value

    with pytest.raises(ValueError):
        validate_classification_response(
            valid_response,
            valid_request,
        )


@pytest.mark.parametrize(
    "field",
    ["candidate_id", "subject", "context", "assertion"],
)
def test_missing_response_field(
    valid_request,
    valid_response,
    field,
):
    del valid_response["classifications"][0][field]

    with pytest.raises(ValueError):
        validate_classification_response(
            valid_response,
            valid_request,
        )


# 4. 판단 불확실성 허용


def test_unknown_classification_is_allowed(
    valid_request,
    valid_response,
):
    valid_response["classifications"][0].update({
        "subject": "unknown",
        "context": "unknown",
        "assertion": "unknown",
    })

    validate_classification_response(
        valid_response,
        valid_request,
    )


# 5. 원본 데이터 보존


def test_validation_does_not_modify_input(
    valid_request,
    valid_response,
):
    original_request = deepcopy(valid_request)
    original_response = deepcopy(valid_response)

    validate_classification_response(
        valid_response,
        valid_request,
    )

    assert valid_request == original_request
    assert valid_response == original_response