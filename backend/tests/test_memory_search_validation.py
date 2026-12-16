import pytest

from agent.memory.memory_search_validation import (
    validate_memory_search_request,
)


def request(**kwargs):
    return {
        "purpose": "이전 상담 확인",
        "search_mode": "metadata",
        **kwargs,
    }


def test_default_values():
    result = validate_memory_search_request(request())

    assert result["limit"] == 5
    assert set(result["memory_types"]) == {
        "consultation_summary",
        "recommendation",
        "user_decision",
    }


@pytest.mark.parametrize("mode", [
    "semantic",
    "keyword",
    "hybrid",
])
def test_query_search_modes(mode):
    result = validate_memory_search_request(
        request(search_mode=mode, query="목돈 마련")
    )

    assert result["search_mode"] == mode
    assert result["query"] == "목돈 마련"


def test_metadata_filters():
    result = validate_memory_search_request(
        request(
            consultation_id="consultation_01",
            event_id="event_01",
            memory_types=["recommendation"],
            limit=3,
        )
    )

    assert result["consultation_id"] == "consultation_01"
    assert result["event_id"] == "event_01"
    assert result["memory_types"] == ["recommendation"]
    assert result["limit"] == 3


def test_whitespace_normalization():
    result = validate_memory_search_request(
        request(
            purpose=" 이전 상담 확인 ",
            search_mode="keyword",
            query=" 적금 ",
        )
    )

    assert result["purpose"] == "이전 상담 확인"
    assert result["query"] == "적금"


@pytest.mark.parametrize("mode", [
    "semantic",
    "keyword",
    "hybrid",
])
def test_query_required(mode):
    with pytest.raises(ValueError):
        validate_memory_search_request(
            request(search_mode=mode)
        )


@pytest.mark.parametrize("overrides", [
    {"purpose": ""},
    {"purpose": None},
    {"purpose": "a" * 1201},
    {"search_mode": "unknown"},
    {"search_mode": None},
    {"query": "unexpected"},
    {"memory_types": []},
    {"memory_types": ["user_preference"]},
    {"memory_types": ["recommendation", "recommendation"]},
    {"memory_types": "recommendation"},
    {"memory_types": [None]},
    {"limit": 0},
    {"limit": 21},
    {"limit": True},
    {"limit": 1.5},
    {"limit": "5"},
    {"consultation_id": ""},
    {"event_id": None},
    {"consultation_id": "a" * 201},
    {"event_id": "invalid\x00id"},
    {"user_id": "another_user"},
    {"authenticated_user_id": "another_user"},
    {"origin": "another_origin"},
])
def test_invalid_request_fields(overrides):
    with pytest.raises(ValueError):
        validate_memory_search_request(
            request(**overrides)
        )


@pytest.mark.parametrize("query", [
    "",
    "   ",
    None,
    123,
    "a" * 4001,
    "invalid\x00query",
])
def test_invalid_query(query):
    with pytest.raises(ValueError):
        validate_memory_search_request(
            request(search_mode="semantic", query=query)
        )


@pytest.mark.parametrize("value", [
    None,
    [],
    "invalid",
    {},
    {"purpose": "상담 확인"},
    {"search_mode": "metadata"},
])
def test_invalid_request_structure(value):
    with pytest.raises(ValueError):
        validate_memory_search_request(value)


@pytest.mark.parametrize("limit", [1, 20])
def test_limit_boundaries(limit):
    result = validate_memory_search_request(
        request(limit=limit)
    )

    assert result["limit"] == limit


def test_request_not_mutated():
    original = request(
        purpose=" 상담 확인 ",
        memory_types=["recommendation"],
    )

    result = validate_memory_search_request(original)

    result["memory_types"].append("user_decision")

    assert original["purpose"] == " 상담 확인 "
    assert original["memory_types"] == ["recommendation"]
