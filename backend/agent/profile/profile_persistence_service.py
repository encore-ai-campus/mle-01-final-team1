from copy import deepcopy
from datetime import date
from typing import Any, TypedDict, Literal
from uuid import UUID

from agent.profile.extraction_pipeline import (
    ExtractionPipelineResult,
    run_extraction_pipeline,
)
from agent.profile.context_classifier import ClassificationModel
from agent.profile.fallback_extractor import FallbackModel
from agent.profile.information_resolution import (
    resolve_processed_candidates,
)
from agent.profile.profile_persistence_pipeline import (
    PersistencePipelineResult,
    run_profile_persistence_pipeline,
)
from agent.profile.profile_db_service import ProfileDBService
from agent.profile.profile_approval_service import (
    ProfileApprovalService,
)


PersistenceStatus = Literal[
    "saved",
    "unchanged",
    "not_saved",
    "failed",
]


class ProfilePersistenceResult(TypedDict):
    status: PersistenceStatus
    extraction: ExtractionPipelineResult
    persistence: PersistencePipelineResult
    unresolved_income_candidates: list[dict]
    save_result: dict | None
    reason: str | None


class ProfilePersistenceService:
    """Coordinate extraction, validation and profile persistence."""

    def __init__(self, authenticated_user_id: UUID):
        if not isinstance(authenticated_user_id, UUID):
            raise ValueError("Authenticated user UUID required")

        self.user_id = authenticated_user_id

        self.profile_db = ProfileDBService(
            authenticated_user_id
        )

        self.approval_service = ProfileApprovalService(
            authenticated_user_id
        )

    def process(
        self,
        user_text: str,
        *,
        turn_id: str,
        classification_model: ClassificationModel,
        as_of: date,
        fallback_model: FallbackModel | None = None,
        codebook: dict[str, Any] | None = None,
        allow_save: bool = False,
        read_session=None,
        before_save=None,
        on_saved=None,
    ) -> ProfilePersistenceResult:
        """Process one user turn using a single save snapshot."""

        if type(as_of) is not date:
            raise ValueError("Invalid reference date")

        if type(allow_save) is not bool:
            raise ValueError("Invalid save permission")

        # 1. Extract and verify information.
        extraction = run_extraction_pipeline(
            user_text,
            turn_id=turn_id,
            classification_model=classification_model,
            fallback_model=fallback_model,
        )

        unresolved_income = deepcopy(
            extraction["extraction"].get(
                "unresolved_candidates", []
            )
        )

        # 2. Resolve persistence eligibility.
        candidates = resolve_processed_candidates(
            extraction["processed_information"]
        )

        # 3. Capture exactly one trusted save snapshot.
        snapshot = None
        snapshot_requested = False

        def read_snapshot(fields: list[str]) -> dict:
            nonlocal snapshot, snapshot_requested

            if snapshot_requested:
                raise RuntimeError(
                    "Profile snapshot already requested"
                )

            snapshot_requested = True

            reader = read_session or self.profile_db
            loaded = reader.get_profile_save_snapshot(
                fields
            )

            if loaded.get("user_id") != str(self.user_id):
                raise ValueError(
                    "Profile snapshot owner mismatch"
                )

            snapshot = deepcopy(loaded)

            return deepcopy(snapshot["profiles"])

        # 4. Validate candidates using captured DB values.
        persistence = run_profile_persistence_pipeline(
            candidates,
            read_snapshot,
            as_of=as_of,
            codebook=codebook,
            unresolved_income_candidates=unresolved_income,
        )

        result: ProfilePersistenceResult = {
            "status": "not_saved",
            "extraction": extraction,
            "persistence": persistence,
            "unresolved_income_candidates": unresolved_income,
            "save_result": None,
            "reason": None,
        }

        # 5. Never persist without server-side permission.
        if not allow_save:
            result["reason"] = "automatic_save_disabled"
            return result

        decisions = [
            item
            for item in persistence["decisions"]
            if item["action"] in {
                "create", "update", "unchanged",
            }
        ]

        if not decisions:
            if any(
                item["status"] == "failed"
                for item in persistence["observations"]
            ):
                result["status"] = "failed"
                result["reason"] = "profile_read_failed"
            else:
                result["reason"] = "no_writable_candidates"

            return result

        if snapshot is None:
            result["status"] = "failed"
            result["reason"] = "profile_snapshot_unavailable"
            return result

        # Check the caller's verified consultation answers before any write.
        if before_save is not None:
            before_save(persistence)

        # 6. Persist using the exact validated snapshot.
        try:
            saved = (
                self.approval_service
                .save_validated_profile_fields(
                    decisions,
                    snapshot,
                    as_of=as_of,
                    codebook=codebook,
                )
            )
        except Exception:
            result["status"] = "failed"
            result["reason"] = "profile_save_failed"
            return result

        result["status"] = saved["status"]
        result["save_result"] = saved

        # Publish actual transaction receipts before any downstream context work.
        if on_saved is not None:
            on_saved(result)

        if read_session is not None and hasattr(read_session, "invalidate"):
            read_session.invalidate()

        return result
