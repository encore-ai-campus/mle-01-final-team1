from uuid import UUID

from agent.profile.context_service import (
    run_prepare_context,
)
from agent.profile.contract_validation import (
    validate_prepare_context_request,
    validate_record_memory_request,
)
from agent.memory.memory_recording import (
    record_consultation_memory,
    process_memory_embeddings,
)


class UnifiedProfileAgent:
    """Unified Profile and Memory execution entry point."""

    def __init__(
        self,
        *,
        authenticated_user_id,
        persistence_service,
        memory_service,
        classification_model,
        fallback_model=None,
        scoped_model=None,
        embedding_service=None,
        codebook=None,
    ):
        if not isinstance(authenticated_user_id, UUID):
            raise ValueError("Authenticated user UUID required")

        if persistence_service.user_id != authenticated_user_id:
            raise ValueError("Profile service owner mismatch")

        self.user_id = authenticated_user_id
        self.persistence_service = persistence_service
        self.memory_service = memory_service
        self.classification_model = classification_model
        self.fallback_model = fallback_model
        self.scoped_model = scoped_model
        self.embedding_service = embedding_service
        self.codebook = codebook

    def prepare_context(
        self,
        request,
        *,
        user_text,
        turn_id,
        consultation_id,
        as_of,
        prior_observations=None,
        answer_observations=None,
        allow_profile_save: bool = False,
        on_profile_saved=None,
    ):
        validate_prepare_context_request(request)

        return run_prepare_context(
            request,
            user_text=user_text,
            turn_id=turn_id,
            consultation_id=consultation_id,
            authenticated_user_id=self.user_id,
            persistence_service=self.persistence_service,
            memory_service=self.memory_service,
            classification_model=self.classification_model,
            fallback_model=self.fallback_model,
            embedding_service=self.embedding_service,
            codebook=self.codebook,
            as_of=as_of,
            prior_observations=prior_observations,
            answer_observations=answer_observations,
            allow_profile_save=allow_profile_save,
            **({"on_profile_saved": on_profile_saved} if on_profile_saved is not None else {}),
        )

    def record_memory(
        self,
        request,
        *,
        consultation_kind,
        consultation_purpose,
        is_hypothetical,
        event_at,
        response=None,
        has_explicit_decision=False,
        verified_target=None,
    ):
        validate_record_memory_request(request)

        return record_consultation_memory(
            self.memory_service,
            request,
            authenticated_user_id=str(self.user_id),
            response=response,
            consultation_kind=consultation_kind,
            consultation_purpose=consultation_purpose,
            is_hypothetical=is_hypothetical,
            event_at=event_at,
            has_explicit_decision=has_explicit_decision,
            verified_target=verified_target,
        )

    def process_embeddings(self, record_result):
        """Execute embedding work separately from memory recording."""

        return process_memory_embeddings(
            self.memory_service,
            record_result,
            authenticated_user_id=str(self.user_id),
            embedding_service=self.embedding_service,
        )
