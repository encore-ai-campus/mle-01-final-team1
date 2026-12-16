import re
from copy import deepcopy

from agent.consultation.context import extract_inputs
from agent.supervisor.context.intake import extract
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.information_conflict import same_value
from agent.profile.numeric_uncertainty import (
    has_uncertain_numeric_expression,
)
from agent.profile.result_validation import (
    information_key,
    validate_information_result,
)
from agent.profile.supervisor_request_adapter import (
    convert_scope,
)


UNSAFE_CONTEXT = re.compile(
    r"아니라|아닌데|말고|정정|수정|취소|"
    r"만약|가정|이라면|라면|한다면|"
    r"친구|부모|동생|배우자|타인|"
    r"하지\s*않|하지\s*못|안\s*할"
)

UNCERTAIN_DURATION = re.compile(
    r"\d+\s*(?:개월|년|달)\s*"
    r"(?:[~～\-–—]|에서|부터|이상|이하|"
    r"초과|미만|정도|가량|쯤|내외|전후)"
)


def extract_scoped_consultation_information(converted):
    """Extract explicit consultation facts from isolated task quotes."""

    text = converted["user_text"]
    turn_id = converted["turn_id"]
    objectives = converted["objectives"]

    if not isinstance(objectives, list):
        raise ValueError("Invalid objectives")

    # Conservative first implementation:
    # do not resolve corrections or hypothetical conditions.
    if (
        UNSAFE_CONTEXT.search(text)
        or has_uncertain_numeric_expression(text)
        or UNCERTAIN_DURATION.search(text)
    ):
        return []

    requests = converted["internal_request"][
        "information_requests"
    ]

    targets = {}

    for request in requests:
        scope = request["scope"]

        if scope["scope_type"] != "task":
            continue

        resolved = resolve_information_field(
            request["field"]
        )

        if resolved["category"] != "consultation":
            continue

        targets.setdefault(
            scope["scope_id"], {}
        )[resolved["field"]] = request

    # Validate objective scopes and locate exact source spans.
    spans = {}

    for objective in objectives:
        if not isinstance(objective, dict):
            raise ValueError("Invalid objective")

        scope = convert_scope(objective["scope"])

        if scope["scope_type"] != "task":
            continue

        template_id = scope["scope_id"]

        if template_id not in targets:
            continue

        quote = objective.get("quote")

        if (
            not isinstance(quote, str)
            or not quote.strip()
            or text.count(quote) != 1
        ):
            continue

        start = text.index(quote)
        end = start + len(quote)

        if template_id in spans:
            raise ValueError("Duplicate objective scope")

        spans[template_id] = (start, end, quote)

    # Overlapping quotes cannot establish independent task ownership.
    blocked = set()

    for left_id, left in spans.items():
        for right_id, right in spans.items():
            if left_id == right_id:
                continue

            if left[0] < right[1] and right[0] < left[1]:
                blocked.update((left_id, right_id))

    observations = []

    for template_id, (_, _, quote) in spans.items():
        if template_id in blocked:
            continue

        common = extract_inputs(quote, turn_id)
        specific = extract(quote, template_id)

        for field, request in targets[template_id].items():
            candidates = [
                row
                for row in (
                    common.get(field),
                    specific.get(field),
                )
                if isinstance(row, dict)
                and row.get("source") == "user_reported"
            ]

            if not candidates:
                continue

            first = candidates[0]

            if any(
                not same_value(
                    first["value"],
                    row["value"],
                )
                for row in candidates[1:]
            ):
                continue

            evidence = first.get("quote")

            if (
                not isinstance(evidence, str)
                or not evidence.strip()
                or len(evidence) > 500
                or evidence not in quote
                or quote.count(evidence) != 1
            ):
                continue

            observation = {
                "field": field,
                "scope": deepcopy(request["scope"]),
                "status": "available",
                "value": deepcopy(first["value"]),
                "source": "user_input",
                "source_ref": turn_id,
                "quote": evidence,
            }

            validate_information_result(observation)

            observations.append(observation)

    return observations
