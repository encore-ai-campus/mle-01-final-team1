from typing import Any, get_args

from agent.profile.contracts import (
    InformationStatus,
    InformationSource,
    ProfileSaveStatus,
    MemoryRetrievalStatus,
    MemoryType,
)

from agent.profile.contract_validation import (
    ProfileContractError,
    require_object,
    require_string,
    validate_keys,
    validate_scope,
    validate_information_field,
    validate_information_request,
)

from agent.profile.information_fields import (
    resolve_information_field,
)

from agent.profile.information_values import (
    validate_information_value,
)


def require_list(value: Any, label: str) -> None:
    if not isinstance(value, list):
        raise ProfileContractError(
            f"{label}: list required"
        )


def validate_value(field: str, value: Any) -> None:
    try:
        validate_information_value(field, value)
    except ValueError as exc:
        raise ProfileContractError(
            f"Invalid information value: {field}"
        ) from exc


def information_key(item: dict) -> tuple:
    scope = item["scope"]

    return (
        validate_information_field(item["field"]),
        scope["scope_type"],
        scope.get("scope_id"),
    )


def validate_information_result(result: Any) -> None:
    require_object(result, "information_result")

    validate_keys(
        result,
        required={"field", "scope", "status"},
        optional={"value", "source", "reason", "source_ref", "quote"},
        label="information_result",
    )

    field = result["field"]

    validate_information_field(field)
    validate_scope(result["scope"])

    status = result["status"]

    if status not in get_args(InformationStatus):
        raise ProfileContractError(
            "Invalid information status"
        )

    if "source" in result:
        if result["source"] not in get_args(InformationSource):
            raise ProfileContractError(
                "Invalid information source"
            )

    if "reason" in result:
        require_string(result["reason"], "reason")

    if "source_ref" in result:
        require_string(result["source_ref"], "source_ref")

        if "source" not in result:
            raise ProfileContractError(
                "Source reference requires source"
            )

    if "quote" in result:
        require_string(result["quote"], "quote")

        if len(result["quote"]) > 500:
            raise ProfileContractError(
                "Information quote too long"
            )

        if not result.get("source_ref"):
            raise ProfileContractError(
                "Quote requires source reference"
            )

        if status != "available":
            raise ProfileContractError(
                "Unavailable information cannot carry verified quote"
            )

    if status == "available":
        if "value" not in result:
            raise ProfileContractError(
                "Available information requires value"
            )

        if "source" not in result:
            raise ProfileContractError(
                "Available information requires source"
            )

        validate_value(field, result["value"])

    elif result.get("value") is not None:
        raise ProfileContractError(
            "Unavailable information must not contain value"
        )


def validate_profile_update_result(result: Any) -> None:
    require_object(result, "profile_update")

    validate_keys(
        result,
        required={"field", "status"},
        optional={"previous_value", "value", "reason", "source_ref"},
        label="profile_update",
    )

    field = result["field"]

    validate_information_field(field)

    resolved = resolve_information_field(field)

    if resolved["category"] != "profile":
        raise ProfileContractError(
            "Only profile fields can be saved to Profile DB"
        )

    status = result["status"]

    if status not in get_args(ProfileSaveStatus):
        raise ProfileContractError(
            "Invalid profile save status"
        )

    if "reason" in result:
        require_string(result["reason"], "reason")

    if "source_ref" in result:
        require_string(result["source_ref"], "source_ref")

    for key in ("previous_value", "value"):
        if result.get(key) is not None:
            validate_value(field, result[key])

    if status in ("saved", "updated", "unchanged"):
        if result.get("value") is None:
            raise ProfileContractError(
                "Successful profile update requires value"
            )

    if status == "updated":
        if "previous_value" not in result:
            raise ProfileContractError(
                "Updated profile requires previous value"
            )

        if result["previous_value"] == result["value"]:
            raise ProfileContractError(
                "Updated profile must contain a changed value"
            )


def validate_pending_question(question: Any) -> None:
    require_object(question, "pending_question")

    validate_keys(
        question,
        required={"field", "scope", "question"},
        optional={"reason"},
        label="pending_question",
    )

    validate_information_field(question["field"])
    validate_scope(question["scope"])
    require_string(question["question"], "question")

    if "reason" in question:
        require_string(question["reason"], "reason")


def validate_retrieved_memory(memory: Any) -> None:
    require_object(memory, "retrieved_memory")

    validate_keys(
        memory,
        required={
            "memory_id",
            "memory_type",
            "content",
            "source_ref",
        },
        optional={
            "consultation_id",
            "target_ref",
            "metadata",
            "similarity_score",
        },
        label="retrieved_memory",
    )

    for field in ("memory_id", "content", "source_ref"):
        require_string(memory[field], field)

    if memory["memory_type"] not in get_args(MemoryType):
        raise ProfileContractError(
            "Invalid memory type"
        )

    for field in ("consultation_id", "target_ref"):
        if memory.get(field) is not None:
            require_string(memory[field], field)

    if "metadata" in memory:
        require_object(memory["metadata"], "metadata")

    if "similarity_score" in memory:
        score = memory["similarity_score"]

        if (
            type(score) not in (int, float)
            or not -1 <= score <= 1
        ):
            raise ProfileContractError(
                "Invalid similarity score"
            )


def validate_memory_context_result(result: Any) -> None:
    require_object(result, "memory_context")

    validate_keys(
        result,
        required={
            "retrieval_status",
            "retrieved_memories",
        },
        optional=set(),
        label="memory_context",
    )

    status = result["retrieval_status"]
    memories = result["retrieved_memories"]

    if status not in get_args(MemoryRetrievalStatus):
        raise ProfileContractError(
            "Invalid memory retrieval status"
        )

    require_list(memories, "retrieved_memories")

    if status == "found" and not memories:
        raise ProfileContractError(
            "Found memory requires retrieved items"
        )

    if status != "found" and memories:
        raise ProfileContractError(
            "Unexpected retrieved memories"
        )

    seen = set()

    for memory in memories:
        validate_retrieved_memory(memory)

        memory_id = memory["memory_id"]

        if memory_id in seen:
            raise ProfileContractError(
                "Duplicate retrieved memory"
            )

        seen.add(memory_id)


def validate_prepare_context_result(result: Any) -> None:
    require_object(result, "prepare_context_result")

    validate_keys(
        result,
        required={
            "status",
            "resolved_information",
            "profile_updates",
            "missing_required_fields",
            "pending_questions",
            "memory",
        },
        optional=set(),
        label="prepare_context_result",
    )

    status = result["status"]

    if status not in (
        "ready",
        "waiting_for_user",
        "failed",
    ):
        raise ProfileContractError(
            "Invalid prepare context status"
        )

    for field in (
        "resolved_information",
        "profile_updates",
        "missing_required_fields",
        "pending_questions",
    ):
        require_list(result[field], field)

    resolved = {}

    for item in result["resolved_information"]:
        validate_information_result(item)

        key = information_key(item)

        if key in resolved:
            raise ProfileContractError(
                "Duplicate resolved information"
            )

        resolved[key] = item

    updated_fields = set()

    for item in result["profile_updates"]:
        validate_profile_update_result(item)

        field = validate_information_field(item["field"])

        if field in updated_fields:
            raise ProfileContractError(
                "Duplicate profile update"
            )

        updated_fields.add(field)

    missing = set()

    for item in result["missing_required_fields"]:
        validate_information_request(item)

        if item["requirement"] == "optional":
            raise ProfileContractError(
                "Optional information cannot be required"
            )

        key = information_key(item)

        if key in missing:
            raise ProfileContractError(
                "Duplicate missing information"
            )

        if key in resolved:
            if resolved[key]["status"] in (
                "available",
                "not_applicable",
            ):
                raise ProfileContractError(
                    "Information cannot be marked as missing"
                )

        missing.add(key)

    questions = set()

    for item in result["pending_questions"]:
        validate_pending_question(item)

        key = information_key(item)

        if key in questions:
            raise ProfileContractError(
                "Duplicate pending question"
            )

        if key not in missing:
            raise ProfileContractError(
                "Question must target missing required information"
            )

        if key in resolved:
            if resolved[key]["status"] == "declined":
                raise ProfileContractError(
                    "Declined information must not be asked again"
                )

        questions.add(key)

    if status == "ready" and (missing or questions):
        raise ProfileContractError(
            "Ready context cannot have missing required information"
        )

    if status == "waiting_for_user" and not questions:
        raise ProfileContractError(
            "Waiting context requires pending questions"
        )

    if status == "failed" and questions:
        raise ProfileContractError(
            "Failed context must not have pending questions"
        )

    validate_memory_context_result(result["memory"])

def validate_memory_record_result(result: Any) -> None:
    require_object(result, "memory_record")

    validate_keys(
        result,
        required={"memory_type", "status"},
        optional={"memory_id", "reason"},
        label="memory_record",
    )

    if result["memory_type"] not in get_args(MemoryType):
        raise ProfileContractError(
            "Invalid memory type"
        )

    status = result["status"]

    if status not in (
        "inserted",
        "updated",
        "duplicate",
        "skipped",
        "failed",
    ):
        raise ProfileContractError(
            "Invalid memory record status"
        )

    if "reason" in result:
        require_string(result["reason"], "reason")

    if "memory_id" in result:
        require_string(result["memory_id"], "memory_id")

    if status in ("inserted", "updated", "duplicate"):
        require_string(
            result.get("memory_id"),
            "memory_id",
        )

    if status in ("skipped", "failed"):
        if "memory_id" in result:
            raise ProfileContractError(
                "Unsuccessful record must not contain memory_id"
            )

    if status == "updated":
        if result["memory_type"] != "consultation_summary":
            raise ProfileContractError(
                "Only consultation summaries can be updated"
            )


def validate_record_memory_result(result: Any) -> None:
    require_object(result, "record_memory_result")

    validate_keys(
        result,
        required={"status", "saved_memories"},
        optional=set(),
        label="record_memory_result",
    )

    status = result["status"]

    if status not in (
        "saved",
        "partial",
        "skipped",
        "duplicate",
        "failed",
        "access_denied",
    ):
        raise ProfileContractError(
            "Invalid record memory status"
        )

    records = result["saved_memories"]

    require_list(records, "saved_memories")

    if status == "access_denied":
        if records:
            raise ProfileContractError(
                "Access denied must not expose memory records"
            )
        return

    statuses = set()
    seen_ids = set()

    for record in records:
        validate_memory_record_result(record)

        statuses.add(record["status"])

        memory_id = record.get("memory_id")

        if memory_id is not None:
            if memory_id in seen_ids:
                raise ProfileContractError(
                    "Duplicate memory record ID"
                )

            seen_ids.add(memory_id)

    has_success = bool(
        statuses & {"inserted", "updated"}
    )

    has_duplicate = "duplicate" in statuses
    has_failure = "failed" in statuses

    if has_failure:
        expected = (
            "partial"
            if has_success or has_duplicate
            else "failed"
        )
    elif has_success:
        expected = "saved"
    elif has_duplicate:
        expected = "duplicate"
    else:
        expected = "skipped"

    if status != expected:
        raise ProfileContractError(
            "Inconsistent memory record status"
        )
