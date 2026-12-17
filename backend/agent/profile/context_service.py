from copy import deepcopy
from uuid import UUID

from agent.profile.contract_validation import (
    validate_prepare_context_request,
)
from agent.profile.result_validation import (
    validate_information_result,
    validate_profile_update_result,
)
from agent.profile.information_projection import (
    project_information,
)
from agent.profile.prepare_context import prepare_context
from agent.profile.information_priority import (
    protect_validated_answers,
)


def collect_profile_updates(persistence_result):
    """Return confirmed persistence receipts only."""

    status = persistence_result["status"]

    if status not in {"saved", "unchanged"}:
        return []

    saved = persistence_result.get("save_result")

    if not isinstance(saved, dict):
        raise ValueError("Missing profile save receipt")

    if saved.get("status") != status:
        raise ValueError("Profile save status mismatch")

    fields = saved.get("fields")

    if not isinstance(fields, list):
        raise ValueError("Invalid profile save fields")

    results = deepcopy(fields)

    for item in results:
        validate_profile_update_result(item)

        if item["status"] not in {
            "saved", "updated", "unchanged",
        }:
            raise ValueError("Invalid successful save receipt")

    return results


def run_prepare_context(
    request,
    *,
    user_text,
    turn_id,
    consultation_id,
    authenticated_user_id,
    persistence_service,
    memory_service,
    classification_model,
    as_of,
    fallback_model=None,
    codebook=None,
    prior_observations=None,
    answer_observations=None,
    embedding_service=None,
):
    """Connect profile processing and consultation context preparation."""

    # 1. Validate the request and authenticated owner.
    validate_prepare_context_request(request)

    if not isinstance(authenticated_user_id, UUID):
        raise ValueError("Authenticated user UUID required")

    if persistence_service.user_id != authenticated_user_id:
        raise ValueError("Profile service owner mismatch")

    for value in (user_text, turn_id, consultation_id):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid consultation input")

    # 2. Validate trusted existing observations.
    observations = []

    for group in (
        prior_observations,
        answer_observations,
    ):
        if group is None:
            continue

        if not isinstance(group, list):
            raise ValueError("Invalid observations")

        for item in group:
            validate_information_result(item)

            scope = item["scope"]

            if (
                scope["scope_type"] == "consultation"
                and scope.get("scope_id") != consultation_id
            ):
                raise ValueError("Consultation scope mismatch")

            observations.append(deepcopy(item))

    # 3. Extract and validate information once.
    processed = persistence_service.process(
        user_text,
        turn_id=turn_id,
        classification_model=classification_model,
        fallback_model=fallback_model,
        as_of=as_of,
        codebook=codebook,
        allow_save=False,
    )

    persistence = processed["persistence"]

    # 4. Reuse profile observations already loaded.
    observations.extend(
        deepcopy(persistence["observations"])
    )

    # 5. Project validated user information.
    observations.extend(
        project_information(
            persistence["candidates"],
            turn_id=turn_id,
            consultation_id=consultation_id,
        )
    )

    # Protect structured answers before final context resolution.
    observations = protect_validated_answers(
        observations,
        answer_observations or [],
    )

    # 6. Return actual save receipts, never inferred success.
    profile_updates = collect_profile_updates(processed)

    # 7. Prepare the final consultation context.
    return prepare_context(
        request,
        observations=observations,
        get_profile_fields=(
            persistence_service.profile_db.get_profile_fields
        ),
        memory_service=memory_service,
        authenticated_user_id=str(authenticated_user_id),
        as_of=as_of,
        profile_updates=profile_updates,
        embedding_service=embedding_service,
    )
