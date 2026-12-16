import pytest

from agent.memory.memory_search_planner import (
    build_memory_search_request,
)


def plan(**kwargs):
    return build_memory_search_request(
        **{
            "memory_policy": "if_relevant",
            "memory_purpose": "이전 저축 상담 확인",
            **kwargs,
        }
    )


def test_memory_not_requested():
    assert plan(memory_policy="none") is None


def test_none_without_purpose():
    assert build_memory_search_request(
        memory_policy="none"
    ) is None


def test_latest_memory():
    result = plan(latest=True)

    assert result["search_mode"] == "metadata"
    assert "query" not in result


def test_consultation_id():
    result = plan(
        consultation_id="consultation_01"
    )

    assert result["search_mode"] == "metadata"
    assert result["consultation_id"] == "consultation_01"


def test_event_id():
    result = plan(event_id="event_01")

    assert result["search_mode"] == "metadata"
    assert result["event_id"] == "event_01"


def test_exact_keyword():
    result = plan(
        exact_keyword="청년도약계좌"
    )

    assert result["search_mode"] == "keyword"
    assert result["query"] == "청년도약계좌"


def test_keyword_with_consultation_filter():
    result = plan(
        exact_keyword="청년도약계좌",
        consultation_id="consultation_01",
    )

    assert result["search_mode"] == "keyword"
    assert result["consultation_id"] == "consultation_01"


def test_semantic_query():
    result = plan(query="목돈 마련 계획")

    assert result["search_mode"] == "semantic"
    assert result["query"] == "목돈 마련 계획"


def test_hybrid_query():
    result = plan(
        query="주거지원 정책",
        memory_types=["recommendation"],
    )

    assert result["search_mode"] == "hybrid"
    assert result["memory_types"] == ["recommendation"]


def test_semantic_query_with_consultation():
    result = plan(
        query="저축 계획",
        consultation_id="consultation_01",
    )

    assert result["search_mode"] == "hybrid"
    assert result["query"] == "저축 계획"


def test_purpose_as_semantic_query():
    result = plan()

    assert result["search_mode"] == "semantic"
    assert result["query"] == "이전 저축 상담 확인"


def test_required_memory():
    result = plan(
        memory_policy="required",
        latest=True,
    )

    assert result["search_mode"] == "metadata"


def test_default_limit():
    assert plan()["limit"] == 5


def test_custom_limit():
    assert plan(limit=3)["limit"] == 3


@pytest.mark.parametrize("policy", [
    None,
    "",
    "unknown",
])
def test_invalid_policy(policy):
    with pytest.raises(ValueError):
        plan(memory_policy=policy)


@pytest.mark.parametrize("purpose", [
    None,
    "",
    "   ",
    123,
])
def test_invalid_purpose(purpose):
    with pytest.raises(ValueError):
        plan(memory_purpose=purpose)


def test_invalid_memory_type():
    with pytest.raises(ValueError):
        plan(memory_types=["user_preference"])


def test_invalid_keyword():
    with pytest.raises(ValueError):
        plan(exact_keyword="")


def test_invalid_query():
    with pytest.raises(ValueError):
        plan(query="")


def test_invalid_latest():
    with pytest.raises(ValueError):
        plan(latest="true")


def test_invalid_limit():
    with pytest.raises(ValueError):
        plan(limit=100)
