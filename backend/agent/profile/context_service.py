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
from agent.profile.information_reader import read_profile_information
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

    source_refs = saved.get("source_refs", {})

    if not isinstance(source_refs, dict):
        raise ValueError("Invalid profile save source refs")

    results = deepcopy(fields)

    for item in results:
        source_ref = source_refs.get(item["field"])

        if source_ref is not None:
            if item["status"] not in {"saved", "updated"}:
                raise ValueError("Unexpected profile save source ref")

            if not isinstance(source_ref, str) or not source_ref.strip():
                raise ValueError("Invalid profile save source ref")

            item["source_ref"] = source_ref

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
    allow_profile_save: bool = False,
    on_profile_saved=None,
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
    begin_read_session = getattr(
        persistence_service.profile_db,
        "begin_read_session",
        None,
    )
    candidate_session = (
        begin_read_session() if callable(begin_read_session) else None
    )
    read_session = (
        candidate_session
        if (
            candidate_session is not None
            and candidate_session.__class__.__name__ == "ProfileReadSession"
            and candidate_session.__class__.__module__ == "agent.profile.profile_db_service"
        )
        else None
    )

    process_kwargs = {
        "turn_id": turn_id,
        "classification_model": classification_model,
        "fallback_model": fallback_model,
        "as_of": as_of,
        "codebook": codebook,
        "allow_save": allow_profile_save,
    }
    if read_session is not None:
        process_kwargs["read_session"] = read_session

    if allow_profile_save:
        def before_save(persistence):
            # Check the same exact-scope observations before the write,
            # without re-running extraction or changing the save snapshot.
            projected = project_information(
                persistence["candidates"],
                turn_id=turn_id,
                consultation_id=consultation_id,
            )
            protect_validated_answers(
                [*observations, *persistence["observations"], *projected],
                answer_observations or [],
            )

        process_kwargs["before_save"] = before_save
        if on_profile_saved is not None:
            def on_saved(result):
                on_profile_saved(collect_profile_updates(result))

            process_kwargs["on_saved"] = on_saved

    processed = persistence_service.process(user_text, **process_kwargs)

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

    get_profile_fields = (
        read_session.get_profile_fields
        if read_session is not None
        else persistence_service.profile_db.get_profile_fields
    )

    # Refresh only fields actually changed by persistence.
    saved_fields = {
        item["field"]
        for item in profile_updates
        if item["status"] in {"saved", "updated"}
    }

    if saved_fields:
        refreshed = read_profile_information(
            [
                {
                    "field": field,
                    "scope": {"scope_type": "global"},
                    "requirement": "optional",
                }
                for field in sorted(saved_fields)
            ],
            get_profile_fields,
        )

        observations = [
            item for item in observations
            if not (
                item["field"] in saved_fields
                and item.get("source") == "profile_db"
            )
        ]

        observations.extend(refreshed)

    # 7. Prepare the final consultation context.
    return prepare_context(
        request,
        observations=observations,
        get_profile_fields=get_profile_fields,
        memory_service=memory_service,
        authenticated_user_id=str(authenticated_user_id),
        as_of=as_of,
        profile_updates=profile_updates,
        embedding_service=embedding_service,
    )
