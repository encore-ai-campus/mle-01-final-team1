from copy import deepcopy

from agent.profile.contract_validation import (
    validate_prepare_context_request,
)
from agent.profile.consistency_validation import (
    validate_prepare_context_consistency,
)
from agent.profile.context_information import (
    collect_context_information,
)
from agent.profile.requirement_resolution import (
    resolve_requirements,
)
from agent.profile.information_questions import (
    build_information_questions,
)
from agent.profile.context_readiness import (
    determine_context_status,
)
from agent.memory.memory_retrieval import (
    retrieve_consultation_memory,
)


def prepare_context(
    request,
    *,
    observations,
    get_profile_fields,
    memory_service,
    authenticated_user_id,
    as_of,
    profile_updates=None,
    embedding_service=None,
):
    """Prepare consultation context using existing services."""

    validate_prepare_context_request(request)

    # 1. Collect requested information.
    collected = collect_context_information(
        request["information_requests"],
        observations,
        get_profile_fields,
        as_of=as_of,
    )

    # 2. Resolve consultation requirements.
    resolution = resolve_requirements(
        request["information_requests"],
        collected,
    )

    # 3. Generate questions only for unresolved requirements.
    questions = build_information_questions(
        resolution["question_required_fields"],
        resolution["resolved_information"],
    )

    # 4. Determine information readiness.
    status = determine_context_status(
        resolution,
        questions,
    )

    # 5. Retrieve memory only when requested.
    memory = retrieve_consultation_memory(
        memory_service,
        authenticated_user_id=authenticated_user_id,
        memory_policy=request["memory_policy"],
        memory_purpose=request.get("memory_purpose"),
        embedding_service=embedding_service,
    )

    # Required memory must not be treated as available
    # when retrieval has failed or found no relevant memory.
    if (
        request["memory_policy"] == "required"
        and memory["retrieval_status"] != "found"
        and status == "ready"
    ):
        status = "failed"

    # 6. Build the public result.
    result = {
        "status": status,
        "resolved_information": (
            resolution["resolved_information"]
        ),
        "profile_updates": deepcopy(
            profile_updates or []
        ),
        "missing_required_fields": (
            resolution["missing_required_fields"]
        ),
        "pending_questions": questions,
        "memory": memory,
    }

    # 7. Validate request/result consistency.
    validate_prepare_context_consistency(
        request,
        result,
    )

    return result
