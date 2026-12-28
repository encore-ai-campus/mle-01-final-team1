from copy import deepcopy
from datetime import date
from uuid import UUID

from agent.profile.contract_validation import (
    validate_prepare_context_request,
)
from agent.profile.consistency_validation import (
    validate_prepare_context_consistency,
)


def bind_unified_context_port(
    agent,
    *,
    authenticated_user_id,
    user_text,
    turn_id,
    consultation_id,
    as_of,
    prior_observations=None,
    answer_observations=None,
):
    """Bind unified context preparation to trusted server context."""

    if not isinstance(authenticated_user_id, UUID):
        raise ValueError("Authenticated user UUID required")

    if agent.user_id != authenticated_user_id:
        raise ValueError("Unified agent owner mismatch")

    if type(as_of) is not date:
        raise ValueError("Invalid reference date")

    for value in (
        user_text,
        turn_id,
        consultation_id,
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid consultation context")

    prior = deepcopy(prior_observations or [])
    answers = deepcopy(answer_observations or [])

    def prepare(request):
        validate_prepare_context_request(request)

        result = agent.prepare_context(
            deepcopy(request),
            user_text=user_text,
            turn_id=turn_id,
            consultation_id=consultation_id,
            as_of=as_of,
            prior_observations=deepcopy(prior),
            answer_observations=deepcopy(answers),
        )

        validate_prepare_context_consistency(
            request,
            result,
        )

        return result

    return prepare


def execute_supervisor_context(
    agent,
    request,
    *,
    authenticated_user_id,
    user_text,
    turn_id,
    consultation_id,
    as_of,
    allow_profile_save: bool = False,
):
    """Execute the versioned Supervisor request using the unified agent."""

    from agent.profile.supervisor_request_adapter import (
        convert_prepare_request,
    )
    from agent.profile.supervisor_observation_adapter import (
        convert_supervisor_observations,
    )
    from agent.profile.scoped_consultation_adapter import (
        extract_scoped_consultation_information,
    )
    from agent.profile.scoped_extraction import (
        supplement_scoped_information,
    )

    # 1. Validate trusted server context.
    if not isinstance(authenticated_user_id, UUID):
        raise ValueError("Authenticated user UUID required")

    if agent.user_id != authenticated_user_id:
        raise ValueError("Unified agent owner mismatch")

    if type(as_of) is not date:
        raise ValueError("Invalid reference date")

    for value in (
        user_text,
        turn_id,
        consultation_id,
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid consultation context")

    if not isinstance(request, dict):
        raise ValueError("Invalid Supervisor request")

    if "user_id" in request or "authenticated_user_id" in request:
        raise ValueError("User identity injection")

    # 2. Convert the external request.
    converted = convert_prepare_request(request)

    if converted["turn_id"] != turn_id:
        raise ValueError("Turn identity mismatch")

    if converted["consultation_id"] != consultation_id:
        raise ValueError("Consultation identity mismatch")

    if converted["user_text"] != user_text:
        raise ValueError("User message mismatch")

    # 3. Reuse trusted information and structured answers.
    existing = convert_supervisor_observations(converted)

    # 4. Extract explicit task-scoped consultation facts.
    scoped = extract_scoped_consultation_information(
        converted
    )

    observations = [
        *existing["prior_observations"],
        *scoped,
    ]

    # Required values the literal grammar missed: a model may only point at
    # an unused amount or period in the user's own words.
    observations.extend(supplement_scoped_information(
        converted,
        [*observations, *existing["answer_observations"]],
        model=agent.scoped_model,
    ))

    # 5. Execute the existing unified agent exactly once.
    internal_request = converted["internal_request"]

    result = agent.prepare_context(
        deepcopy(internal_request),
        user_text=user_text,
        turn_id=turn_id,
        consultation_id=consultation_id,
        as_of=as_of,
        prior_observations=deepcopy(observations),
        answer_observations=deepcopy(
            existing["answer_observations"]
        ),
        allow_profile_save=allow_profile_save,
    )

    # 6. Validate the internal result.
    validate_prepare_context_consistency(
        internal_request,
        result,
    )

    # Retrieve historical context only when requested.
    from agent.profile.scoped_memory_adapter import (
        retrieve_scoped_memory,
    )

    memory_context = []

    if converted["memory_scopes"]:
        memory_context = retrieve_scoped_memory(
            converted,
            memory_service=agent.memory_service,
            authenticated_user_id=authenticated_user_id,
            embedding_service=agent.embedding_service,
        )

    return {
        "converted_request": converted,
        "internal_result": result,
        "provenance": existing["provenance"],
        "memory_context": memory_context,
    }



def bind_supervisor_context_port(
    agent,
    *,
    authenticated_user_id,
    user_text,
    turn_id,
    consultation_id,
    as_of,
    allow_profile_save: bool = False,
):
    """Bind the versioned Supervisor context port."""

    if not isinstance(authenticated_user_id, UUID):
        raise ValueError("Authenticated user UUID required")

    if agent.user_id != authenticated_user_id:
        raise ValueError("Unified agent owner mismatch")

    if type(as_of) is not date:
        raise ValueError("Invalid reference date")

    for value in (
        user_text,
        turn_id,
        consultation_id,
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid consultation context")

    def prepare(request):
        from agent.profile.supervisor_response_adapter import (
            convert_prepare_response,
        )

        execution = execute_supervisor_context(
            agent,
            deepcopy(request),
            authenticated_user_id=authenticated_user_id,
            user_text=user_text,
            turn_id=turn_id,
            consultation_id=consultation_id,
            as_of=as_of,
            allow_profile_save=allow_profile_save,
        )

        return convert_prepare_response(execution)

    return prepare
