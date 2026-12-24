from copy import deepcopy
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from agent.profile.scoped_memory_adapter import (
    retrieve_scoped_memory,
)


OWNER = uuid4()

SAVING = "template:saving_recommendation"
DEPOSIT = "template:deposit_allocation"


def spec(
    scope=SAVING,
    policy="required",
    allowed=True,
    reference="지난번 적금",
):
    return {
        "scope": scope,
        "policy": policy,
        "purpose": ["이전 상담 확인"],
        "reference": reference,
        "allow_long_term": allowed,
    }


def converted(*scopes):
    return {
        "memory_scopes": list(scopes),
        "allow_long_term_memory": True,
    }


@pytest.fixture
def search(monkeypatch):
    mock = MagicMock()

    mock.return_value = {
        "retrieval_status": "found",
        "retrieved_memories": [{
            "memory_id": str(uuid4()),
            "memory_type": "recommendation",
            "content": "이전 적금 상담 결과",
            "source_ref": "advice_01",
        }],
    }

    monkeypatch.setattr(
        "agent.profile.scoped_memory_adapter."
        "retrieve_consultation_memory",
        mock,
    )

    return mock


def retrieve(req, **kwargs):
    return retrieve_scoped_memory(
        req,
        memory_service=MagicMock(),
        authenticated_user_id=OWNER,
        **kwargs,
    )


def test_no_scopes(search):
    assert retrieve(converted()) == []

    search.assert_not_called()


def test_none_policy(search):
    result = retrieve(
        converted(spec(policy="none"))
    )

    assert result[0]["retrieval_status"] == "not_requested"

    search.assert_not_called()


def test_scope_optout(search):
    result = retrieve(
        converted(spec(allowed=False))
    )

    assert result[0]["retrieval_status"] == "not_requested"

    search.assert_not_called()


def test_global_optout(search):
    req = converted(spec())
    req["allow_long_term_memory"] = False

    result = retrieve(req)

    assert result[0]["retrieval_status"] == "not_requested"

    search.assert_not_called()


def test_required_memory_search(search):
    result = retrieve(converted(spec()))

    assert result[0]["retrieval_status"] == "found"

    search.assert_called_once()


def test_optional_memory_search(search):
    result = retrieve(
        converted(spec(policy="if_relevant"))
    )

    assert result[0]["retrieval_status"] == "found"


def test_authenticated_owner_forwarded(search):
    retrieve(converted(spec()))

    assert search.call_args.kwargs[
        "authenticated_user_id"
    ] == str(OWNER)


def test_reference_used_as_query(search):
    reference = "이전에 비슷한 저축 상담"

    retrieve(converted(spec(reference=reference)))

    assert search.call_args.kwargs[
        "query"
    ] == reference


def test_historical_memory_types_only(search):
    retrieve(converted(spec(
        reference="이전에 비슷한 저축 상담"
    )))

    assert set(
        search.call_args.kwargs["memory_types"]
    ) == {
        "consultation_summary",
        "recommendation",
        "user_decision",
    }


def test_duplicate_search_reused(search):
    result = retrieve(converted(
        spec(SAVING),
        spec(DEPOSIT),
    ))

    assert len(result) == 2

    search.assert_called_once()


def test_same_reference_different_purpose_reuses_search(search):
    first = spec(SAVING, reference="previous recommendation")
    second = spec(DEPOSIT, reference="previous recommendation")
    second["purpose"] = ["compare a deposit"]

    result = retrieve(converted(first, second))

    assert len(result) == 2
    assert result[0]["scope"] != result[1]["scope"]
    search.assert_called_once()


def test_distinct_queries_searched(search):
    retrieve(converted(
        spec(SAVING),
        spec(DEPOSIT, reference="지난번 예금"),
    ))

    assert search.call_count == 2


def test_cache_not_shared_between_requests(search):
    req = converted(spec())

    retrieve(req)
    retrieve(req)

    assert search.call_count == 2


def test_found_is_not_resolved_reference(search):
    result = retrieve(converted(spec()))[0]

    assert result["retrieval_status"] == "found"
    assert result["reference_status"] == "unresolved"


def test_memory_usage_is_reference_only(search):
    result = retrieve(converted(spec()))[0]

    assert result["items"][0]["usage"] == "reference_only"
    assert result["items"][0]["origin"] == "memory"


@pytest.mark.parametrize("status", [
    "failed",
    "no_match",
    "access_denied",
])
def test_empty_search_status(search, status):
    search.return_value = {
        "retrieval_status": status,
        "retrieved_memories": [],
    }

    result = retrieve(converted(spec()))[0]

    assert result["retrieval_status"] == status
    assert result["items"] == []
    assert result["reference_status"] == "unresolved"


def test_access_denied_clears_all_results(search):
    found = deepcopy(search.return_value)

    search.side_effect = [
        found,
        {
            "retrieval_status": "access_denied",
            "retrieved_memories": [],
        },
    ]

    results = retrieve(converted(
        spec(SAVING),
        spec(DEPOSIT, reference="지난번 예금"),
    ))

    assert all(
        row["retrieval_status"] == "access_denied"
        and not row["items"]
        for row in results
    )


def test_duplicate_scope_rejected(search):
    with pytest.raises(ValueError):
        retrieve(converted(spec(), spec()))


def test_embedding_service_forwarded(search):
    embedding = MagicMock()

    retrieve(
        converted(spec()),
        embedding_service=embedding,
    )

    assert search.call_args.kwargs[
        "embedding_service"
    ] is embedding


def test_input_not_mutated(search):
    req = converted(spec())
    original = deepcopy(req)

    retrieve(req)

    assert req == original
