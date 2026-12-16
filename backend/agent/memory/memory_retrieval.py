from .memory_record_validation import (
    validate_memory_owner,
)
from .memory_search_planner import (
    build_memory_search_request,
)
from .memory_relevance import (
    select_relevant_memories,
)


def _result(status):
    return {
        "retrieval_status": status,
        "retrieved_memories": [],
    }


def retrieve_consultation_memory(
    service,
    *,
    authenticated_user_id,
    memory_policy,
    memory_purpose=None,
    query=None,
    exact_keyword=None,
    consultation_id=None,
    event_id=None,
    memory_types=None,
    recommendation_category=None,
    decision=None,
    latest=False,
    limit=5,
    embedding_service=None,
):
    """Execute the unified consultation memory retrieval flow."""

    # 1. Validate the retrieval policy and build a search request.
    try:
        request = build_memory_search_request(
            memory_policy=memory_policy,
            memory_purpose=memory_purpose,
            query=query,
            exact_keyword=exact_keyword,
            consultation_id=consultation_id,
            event_id=event_id,
            memory_types=memory_types,
            recommendation_category=recommendation_category,
            decision=decision,
            latest=latest,
            limit=limit,
        )
    except (ValueError, TypeError):
        return _result("failed")

    # 2. Skip retrieval when memory is not requested.
    if request is None:
        return _result("not_requested")

    # 3. Validate authenticated ownership.
    if not validate_memory_owner(authenticated_user_id):
        return _result("access_denied")

    # 4. Execute the selected search.
    try:
        search_result = service.search_consultation_memories(
            request,
            authenticated_user_id=authenticated_user_id,
            embedding_service=embedding_service,
        )
    except Exception:
        return _result("failed")

    # 5. Select relevant memories and return the Profile contract.
    return select_relevant_memories(
        request,
        search_result,
    )
