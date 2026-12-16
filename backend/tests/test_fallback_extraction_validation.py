from copy import deepcopy

import pytest

from agent.profile.fallback_extraction_validation import (
    ALLOWED_FALLBACK_FIELDS,
    validate_fallback_request,
    validate_fallback_response,
    validate_fallback_candidate,
    validate_fallback_field,
)


@pytest.fixture
def request_data():
    return {
        "user_text": "저는 26살이고 취업을 준비하고 있어요.",
        "allowed_fields": [
            "basic_profile.age",
            "basic_profile.employment_status",
        ],
        "existing_candidates": [
            {
                "field": "basic_profile.age",
                "raw_value": 26,
                "quote": "26살",
            }
        ],
        "unresolved_income_quotes": [],
    }


@pytest.fixture
def candidate():
    return {
        "field": "basic_profile.employment_status",
        "raw_value": "job_seeking",
        "quote": "취업을 준비하고 있어요",
    }


# 1. Valid requests and responses

def test_valid_request(request_data):
    validate_fallback_request(request_data)


def test_valid_response(request_data, candidate):
    validate_fallback_response(
        {"candidates": [candidate]},
        request=request_data,
    )


def test_empty_response(request_data):
    validate_fallback_response(
        {"candidates": []},
        request=request_data,
    )


def test_empty_existing_candidates(request_data):
    request_data["existing_candidates"] = []
    validate_fallback_request(request_data)


def test_empty_allowed_fields(request_data):
    request_data["allowed_fields"] = []
    validate_fallback_request(request_data)


# 2. Field validation

@pytest.mark.parametrize(
    "field",
    sorted(ALLOWED_FALLBACK_FIELDS),
)
def test_supported_fields(field):
    assert validate_fallback_field(field) == field


@pytest.mark.parametrize(
    "field",
    [
        "unknown_field",
        "basic_profile.risk_tolerance",
        "basic_profile.goals",
        "financial_profile.holdings",
        "financial_profile.liabilities",
        "financial_profile.policy_benefits",
        "term_months",
        "user_id",
    ],
)
def test_unsupported_fields(field):
    with pytest.raises(ValueError):
        validate_fallback_field(field)


def test_field_alias():
    assert validate_fallback_field("age") == "basic_profile.age"


def test_duplicate_allowed_fields(request_data):
    request_data["allowed_fields"].append("basic_profile.age")

    with pytest.raises(ValueError):
        validate_fallback_request(request_data)


def test_duplicate_field_alias(request_data):
    request_data["allowed_fields"].append("age")

    with pytest.raises(ValueError):
        validate_fallback_request(request_data)


def test_field_not_allowed(request_data, candidate):
    request_data["allowed_fields"] = ["basic_profile.age"]

    with pytest.raises(ValueError):
        validate_fallback_response(
            {"candidates": [candidate]},
            request=request_data,
        )


# 3. Raw value validation

@pytest.mark.parametrize(
    "value",
    [None, [], {}, 1.5, "", "   "],
)
def test_invalid_raw_values(request_data, candidate, value):
    candidate["raw_value"] = value

    with pytest.raises(ValueError):
        validate_fallback_candidate(
            candidate,
            user_text=request_data["user_text"],
        )


@pytest.mark.parametrize("value", [0, False, True, 26, "job_seeking"])
def test_supported_raw_types(request_data, candidate, value):
    candidate["raw_value"] = value

    validate_fallback_candidate(
        candidate,
        user_text=request_data["user_text"],
    )


# 4. Quote validation

@pytest.mark.parametrize(
    "quote",
    ["", "   ", "현재 직장인입니다", None],
)
def test_invalid_quote(request_data, candidate, quote):
    candidate["quote"] = quote

    with pytest.raises(ValueError):
        validate_fallback_candidate(
            candidate,
            user_text=request_data["user_text"],
        )


# 5. Duplicate validation

def test_existing_candidate_duplicate(request_data):
    existing = deepcopy(request_data["existing_candidates"][0])

    with pytest.raises(ValueError):
        validate_fallback_response(
            {"candidates": [existing]},
            request=request_data,
        )


def test_duplicate_with_alias(request_data):
    existing = deepcopy(request_data["existing_candidates"][0])
    existing["field"] = "age"

    with pytest.raises(ValueError):
        validate_fallback_response(
            {"candidates": [existing]},
            request=request_data,
        )


def test_duplicate_response_candidates(request_data, candidate):
    with pytest.raises(ValueError):
        validate_fallback_response(
            {"candidates": [candidate, deepcopy(candidate)]},
            request=request_data,
        )


def test_same_field_different_values():
    request = {
        "user_text": "저는 26살이고 친구는 28살입니다.",
        "allowed_fields": ["basic_profile.age"],
        "existing_candidates": [
            {
                "field": "basic_profile.age",
                "raw_value": 26,
                "quote": "26살",
            }
        ],
        "unresolved_income_quotes": [],
    }

    response = {
        "candidates": [
            {
                "field": "basic_profile.age",
                "raw_value": 28,
                "quote": "28살",
            }
        ]
    }

    validate_fallback_response(response, request=request)


# 6. Unresolved income protection

@pytest.mark.parametrize(
    "field",
    [
        "financial_profile.monthly_net_income_krw",
        "financial_profile.annual_gross_income_krw",
    ],
)
def test_unresolved_income_blocked(field):
    request = {
        "user_text": "월급 300만원입니다.",
        "allowed_fields": [field],
        "existing_candidates": [],
        "unresolved_income_quotes": ["월급 300만원"],
    }

    response = {
        "candidates": [
            {
                "field": field,
                "raw_value": 3000000,
                "quote": "월급 300만원",
            }
        ]
    }

    with pytest.raises(ValueError):
        validate_fallback_response(response, request=request)


def test_unresolved_income_allows_other_fields(
    request_data,
    candidate,
):
    request_data["user_text"] += " 월급은 300만원입니다."
    request_data["unresolved_income_quotes"] = ["월급은 300만원"]

    validate_fallback_response(
        {"candidates": [candidate]},
        request=request_data,
    )


def test_invalid_unresolved_quote(request_data):
    request_data["unresolved_income_quotes"] = ["없는 문장"]

    with pytest.raises(ValueError):
        validate_fallback_request(request_data)


# 7. Contract validation

@pytest.mark.parametrize(
    "key",
    [
        "user_text",
        "allowed_fields",
        "existing_candidates",
        "unresolved_income_quotes",
    ],
)
def test_missing_request_key(request_data, key):
    del request_data[key]

    with pytest.raises(ValueError):
        validate_fallback_request(request_data)


@pytest.mark.parametrize(
    "key",
    ["field", "raw_value", "quote"],
)
def test_missing_candidate_key(request_data, candidate, key):
    del candidate[key]

    with pytest.raises(ValueError):
        validate_fallback_candidate(
            candidate,
            user_text=request_data["user_text"],
        )


@pytest.mark.parametrize(
    "key",
    ["user_id", "turn_id", "method", "subject", "context", "scope"],
)
def test_extra_candidate_key(request_data, candidate, key):
    candidate[key] = "invalid"

    with pytest.raises(ValueError):
        validate_fallback_candidate(
            candidate,
            user_text=request_data["user_text"],
        )


@pytest.mark.parametrize(
    "key",
    [
        "allowed_fields",
        "existing_candidates",
        "unresolved_income_quotes",
    ],
)
def test_invalid_request_list(request_data, key):
    request_data[key] = {}

    with pytest.raises(ValueError):
        validate_fallback_request(request_data)


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"candidates": None},
        {"candidates": {}},
        {"candidates": [], "extra": True},
    ],
)
def test_invalid_response(request_data, response):
    with pytest.raises(ValueError):
        validate_fallback_response(
            response,
            request=request_data,
        )


def test_request_not_mutated(request_data, candidate):
    original = deepcopy(request_data)

    validate_fallback_response(
        {"candidates": [candidate]},
        request=request_data,
    )

    assert request_data == original
