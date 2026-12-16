from .memory_record_builder import build_memory_records
from .memory_record_validation import validate_memory_owner

from agent.profile.contract_validation import (
    validate_record_memory_request,
)
from agent.profile.result_validation import (
    validate_record_memory_result,
)


def _result(status):
    return {
        "status": status,
        "saved_memories": [],
    }


def normalize_record_result(result):
    """Adapt PostgreSQL writer receipts to the Profile contract."""

    if not isinstance(result, dict):
        raise ValueError("Invalid memory save result")

    status = result["status"]

    if status not in {
        "saved", "partial", "duplicate",
        "skipped", "failed", "access_denied",
    }:
        raise ValueError("Invalid memory save status")

    if status == "access_denied":
        return _result("access_denied")

    records = result["saved_memories"]

    if not isinstance(records, list):
        raise ValueError("Invalid memory receipts")

    normalized = []

    for item in records:
        if not isinstance(item, dict):
            raise ValueError("Invalid memory receipt")

        receipt = dict(item)

        if receipt.get("status") == "skipped":
            receipt.pop("memory_id", None)

        normalized.append(receipt)

    statuses = {
        item["status"]
        for item in normalized
    }

    # Only reconcile the known Writer/Profile mismatch.
    if status == "partial" and "skipped" in statuses:
        if statuses <= {"inserted", "updated", "duplicate", "skipped"}:
            if statuses & {"inserted", "updated"}:
                status = "saved"
            elif "duplicate" in statuses:
                status = "duplicate"

    result = {
        "status": status,
        "saved_memories": normalized,
    }

    validate_record_memory_result(result)

    return result


def record_consultation_memory(
    service,
    request,
    *,
    authenticated_user_id,
    response=None,
    consultation_kind,
    consultation_purpose,
    is_hypothetical,
    event_at,
    has_explicit_decision=False,
    verified_target=None,
):
    """Persist verified consultation or user decision memories."""

    if not validate_memory_owner(authenticated_user_id):
        return _result("access_denied")

    try:
        validate_record_memory_request(request)

        if request["event_type"] == "user_decision":
            from .memory_decision_builder import (
                build_user_decision_records,
            )

            records = build_user_decision_records(
                request,
                consultation_kind=consultation_kind,
                is_hypothetical=is_hypothetical,
                has_explicit_decision=has_explicit_decision,
                verified_target=verified_target,
            )

        else:
            records = build_memory_records(
                request,
                response=response,
                consultation_kind=consultation_kind,
                consultation_purpose=consultation_purpose,
                is_hypothetical=is_hypothetical,
            )

        if not records:
            return _result("skipped")

        result = service.save_memory_records(
            records,
            authenticated_user_id=authenticated_user_id,
            event_at=event_at,
        )

        return normalize_record_result(result)

    except Exception:
        return _result("failed")



def collect_embedding_targets(record_result):
    """Collect persisted memory IDs eligible for embedding."""

    validate_record_memory_result(record_result)

    targets = []

    for item in record_result["saved_memories"]:
        if item["status"] not in {
            "inserted",
            "updated",
            "duplicate",
        }:
            continue

        memory_id = item["memory_id"]

        if memory_id not in targets:
            targets.append(memory_id)

    return targets


def process_memory_embeddings(
    service,
    record_result,
    *,
    authenticated_user_id,
    embedding_service=None,
):
    """Process embeddings separately from text persistence."""

    if not validate_memory_owner(authenticated_user_id):
        return {
            "status": "access_denied",
            "results": [],
        }

    try:
        targets = collect_embedding_targets(record_result)
    except (ValueError, TypeError, KeyError):
        return {
            "status": "failed",
            "results": [],
        }

    if not targets:
        return {
            "status": "skipped",
            "results": [],
        }

    results = []

    for memory_id in targets:
        try:
            result = service.ensure_memory_embedding(
                memory_id,
                authenticated_user_id=authenticated_user_id,
                embedding_service=embedding_service,
            )

            status = result["status"]

            if status not in {
                "saved",
                "unchanged",
                "skipped",
                "failed",
                "not_found",
                "access_denied",
            }:
                status = "failed"

        except Exception:
            status = "failed"

        if status == "access_denied":
            return {
                "status": "access_denied",
                "results": [],
            }

        results.append({
            "memory_id": memory_id,
            "status": status,
        })

    statuses = {item["status"] for item in results}

    successful = statuses & {"saved", "unchanged"}
    unsuccessful = statuses & {"failed", "not_found"}

    if unsuccessful:
        status = "partial" if successful else "failed"
    elif statuses == {"skipped"}:
        status = "skipped"
    elif "skipped" in statuses:
        status = "partial"
    else:
        status = "completed"

    return {
        "status": status,
        "results": results,
    }

