from copy import deepcopy
from uuid import uuid4

from agent.profile.contract_validation import ProfileContractError
from agent.profile.result_validation import (
    information_key,
    validate_pending_question,
)
from agent.profile.information_fields import resolve_information_field
from agent.supervisor.contracts import validate_questions


def adapt_information_questions(
    questions: list[dict],
    *,
    reserved_ids: set[str] | None = None,
) -> dict:
    """Convert Profile questions into legacy question drafts."""

    if not isinstance(questions, list):
        raise ProfileContractError("Invalid information questions")

    used_ids = set(reserved_ids or ())
    seen = set()
    drafts = []
    bindings = {}

    for question in questions:
        validate_pending_question(question)

        key = information_key(question)

        if key in seen:
            raise ProfileContractError("Duplicate information question")

        seen.add(key)

        resolved = resolve_information_field(question["field"])
        field = resolved["field"]
        category = resolved["category"]
        scope = question["scope"]
        scope_type = scope["scope_type"]

        # Task scope needs verified execution-plan ownership.
        # Do not guess its scenario or target.
        if scope_type == "task":
            raise ProfileContractError(
                "Task questions require execution plan integration"
            )

        # Legacy goals normalization may change their meaning.
        if category == "consultation" and field == "goals":
            raise ProfileContractError(
                "Consultation goals require a dedicated adapter"
            )

        target = (
            "profile"
            if category == "profile"
            else "supervisor"
        )

        legacy_field = (
            "age"
            if category == "derived"
            else field
        )

        question_id = f"profile_ask_{uuid4().hex}"

        while question_id in used_ids:
            question_id = f"profile_ask_{uuid4().hex}"

        used_ids.add(question_id)

        drafts.append({
            "id": question_id,
            "question": question["question"],
            "fields": [legacy_field],
            "target": target,
            "scenario_id": (
                scope["scope_id"]
                if scope_type == "scenario"
                else None
            ),
            "status": "pending",
        })

        bindings[question_id] = deepcopy(question)

    pending_input = validate_questions(drafts) if drafts else []

    # Ensure legacy normalization did not change field identity.
    for draft in pending_input:
        original = bindings[draft["id"]]

        expected = resolve_information_field(
            original["field"]
        )["field"]

        actual = resolve_information_field(
            draft["fields"][0]
        )["field"]

        if actual != expected:
            raise ProfileContractError(
                "Legacy question field mismatch"
            )

    return {
        "pending_input": pending_input,
        "question_bindings": bindings,
    }
