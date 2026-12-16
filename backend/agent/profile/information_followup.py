from copy import deepcopy

from agent.profile.contract_validation import ProfileContractError
from agent.profile.result_validation import (
    information_key,
    validate_information_result,
    validate_pending_question,
)
from agent.profile.information_answer_adapter import (
    convert_validated_answers,
)
from agent.profile.information_refusal import (
    resolve_unavailable_reply,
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


USER_SOURCES = frozenset({
    "user_input",
    "current_consultation",
    "temporary_scenario",
})


def process_information_followup(
    requests: list[dict],
    observations: list[dict],
    question_bindings: dict[str, dict],
    pending_question_ids: list[str],
    *,
    validated_answers: dict[str, dict] | None = None,
    reply_text: str = "",
    reply_question_id: str | None = None,
) -> dict:
    """Process scoped follow-up answers without database writes."""

    if not isinstance(observations, list):
        raise ProfileContractError("Invalid observations")

    for observation in observations:
        validate_information_result(observation)

    if not isinstance(question_bindings, dict):
        raise ProfileContractError("Invalid question bindings")

    if not isinstance(pending_question_ids, list):
        raise ProfileContractError("Invalid pending question IDs")

    active = {}

    for qid in pending_question_ids:
        if not isinstance(qid, str) or not qid.strip():
            raise ProfileContractError("Invalid question ID")

        if qid in active or qid not in question_bindings:
            raise ProfileContractError("Invalid pending binding")

        binding = question_bindings[qid]
        validate_pending_question(binding)
        active[qid] = binding

    answers = (
        {} if validated_answers is None
        else validated_answers
    )

    if not isinstance(answers, dict):
        raise ProfileContractError("Invalid validated answers")

    if any(qid not in active for qid in answers):
        raise ProfileContractError("Unknown or stale answer ID")

    accepted = convert_validated_answers(active, answers)

    unavailable = resolve_unavailable_reply(
        active,
        pending_question_ids,
        reply_text,
        question_id=reply_question_id,
    )

    if set(answers) & set(unavailable["handled_question_ids"]):
        raise ProfileContractError(
            "Conflicting answer and unavailable reply"
        )

    incoming = accepted + unavailable["observations"]

    incoming_keys = {
        information_key(item)
        for item in incoming
    }

    # Replace earlier consultation observations only.
    # Preserve database observations and unrelated scopes.
    merged = [
        deepcopy(item)
        for item in observations
        if not (
            information_key(item) in incoming_keys
            and item.get("source") in USER_SOURCES
        )
    ]

    merged.extend(deepcopy(incoming))

    resolution = resolve_requirements(requests, merged)

    pending_questions = build_information_questions(
        resolution["question_required_fields"],
        resolution["resolved_information"],
    )

    status = determine_context_status(
        resolution,
        pending_questions,
    )

    handled = (
        set(answers)
        | set(unavailable["handled_question_ids"])
    )

    return {
        "status": status,
        "observations": merged,
        "resolution": resolution,
        "pending_questions": pending_questions,
        "handled_question_ids": [
            qid for qid in pending_question_ids
            if qid in handled
        ],
        "deferred_question_ids": (
            unavailable["deferred_question_ids"]
        ),
    }
