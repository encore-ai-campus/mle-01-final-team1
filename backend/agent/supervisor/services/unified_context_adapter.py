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
