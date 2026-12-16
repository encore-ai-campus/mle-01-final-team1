from copy import deepcopy

from agent.profile.contracts import (
    InformationResult,
    PendingInformationQuestion,
)
from agent.profile.contract_validation import (
    ProfileContractError,
)
from agent.profile.result_validation import (
    information_key,
    validate_pending_question,
    validate_information_result,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.information_values import (
    validate_information_value,
)


def convert_validated_answers(
    question_bindings: dict[str, PendingInformationQuestion],
    answers_by_id: dict[str, dict],
) -> list[InformationResult]:
    """Convert validated clarification answers into scoped observations."""

    if not isinstance(question_bindings, dict):
        raise ProfileContractError("Invalid question bindings")

    if not isinstance(answers_by_id, dict):
        raise ProfileContractError("Invalid clarification answers")

    seen_bindings = set()

    for question_id, question in question_bindings.items():
        if not isinstance(question_id, str) or not question_id.strip():
            raise ProfileContractError("Invalid question ID")

        validate_pending_question(question)

        key = information_key(question)

        if key in seen_bindings:
            raise ProfileContractError("Duplicate question binding")

        seen_bindings.add(key)

    observations = []

    for question_id, answers in answers_by_id.items():
        if question_id not in question_bindings:
            raise ProfileContractError("Unknown question ID")

        if not isinstance(answers, dict) or len(answers) != 1:
            raise ProfileContractError("Expected exactly one answer field")

        question = question_bindings[question_id]
        field, value = next(iter(answers.items()))

        expected = resolve_information_field(
            question["field"]
        )["field"]

        actual = resolve_information_field(field)["field"]

        if actual != expected:
            raise ProfileContractError("Answer field mismatch")

        validate_information_value(expected, value)

        scope = deepcopy(question["scope"])

        source = (
            "temporary_scenario"
            if scope["scope_type"] == "scenario"
            else "user_input"
        )

        observation = {
            "field": expected,
            "scope": scope,
            "status": "available",
            "value": deepcopy(value),
            "source": source,
        }

        validate_information_result(observation)

        observations.append(observation)

    return observations
