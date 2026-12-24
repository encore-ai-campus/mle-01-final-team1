import re
from copy import deepcopy

from agent.consultation.amounts import _PLAN_NEGATED, DURATION, MONEY, literal_clauses, unsafe_statement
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
    validate_information_result,
)
from agent.profile.supervisor_request_adapter import (
    convert_scope,
)
from agent.supervisor.node_planning.registry import REGISTRY


# A cue is unsafe only in a clause that carries a number; see unsafe_statement.
UNSAFE_CONTEXT = (
    r"아니라|아닌데|말고|"
    r"만약|이라면|라면|한다면|"
    r"친구|부모|동생|배우자|타인|"
    r"하지\s*않|하지\s*못|안\s*할"
)
CORRECTED = r"정정|수정|취소|" + _PLAN_NEGATED

UNCERTAIN_DURATION = re.compile(
    r"\d+\s*(?:개월|년|달)\s*"
    r"(?:[~～\-–—]|에서|부터|이상|이하|"
    r"초과|미만|정도|가량|쯤|내외|전후)"
)


# "가입 기간은 아직 정하지 못했어" leaves one named choice open; it does not
# negate the other values the user stated.
UNDECIDED = re.compile(
    r"(?P<subject>기간|만기|금액|납입액|상품|은행)\s*(?:은|는|을|를|이|가|도)?\s*"
    r"(?:아직\s*)?(?:결정|정)하지\s*(?:못|않)"
)

UNDECIDED_KINDS = {
    "기간": "months",
    "만기": "months",
    "금액": "money",
    "납입액": "money",
}

# The existing registry owns each consultation field's label and value kind.
REQUIREMENTS = {
    (template_id, item.field): item
    for template_id, template in REGISTRY.items()
    for item in template.requirements
}


def occurrences(evidence, text):
    """How often this amount or period is written, not how often its digits are.

    "5천만원" is written once in "1억 5천만원인데 내 돈은 5천만원".
    """
    for pattern in (MONEY, DURATION):
        if re.fullmatch(pattern, evidence):
            return sum(m[0] == evidence for m in re.finditer(pattern, text))
    return text.count(evidence)


def scoped_targets(converted):
    """Return requested consultation fields and isolated quotes per task.

    An empty result means the message cannot support exact scoped facts.
    """

    text = converted["user_text"]
    objectives = converted["objectives"]

    if not isinstance(objectives, list):
        raise ValueError("Invalid objectives")

    # Conservative first implementation:
    # do not resolve corrections or hypothetical conditions.
    undecided = {
        UNDECIDED_KINDS.get(match["subject"])
        for match in UNDECIDED.finditer(text)
    }

    # A non-local "assume all of this" has no narrower scope to isolate.
    if re.search(r'(?:^|[.!?;\n])\s*가정', text):
        return {}, {}

    if (
        unsafe_statement(UNDECIDED.sub(" ", text), UNSAFE_CONTEXT, always=CORRECTED)
        or has_uncertain_numeric_expression(text)
        or UNCERTAIN_DURATION.search(text)
    ):
        return {}, {}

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

        requirement = REQUIREMENTS.get(
            (scope["scope_id"], resolved["field"])
        )

        # Never fill a value the user explicitly left open.
        if requirement is not None and requirement.kind in undecided:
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

        # A separate hypothetical clause must not overwrite an actual holding.
        # Keep decimal points and thousands separators inside numeric quotes.
        literal = literal_clauses(quote)
        if literal.strip(" ,.!?;。\n"):
            spans[template_id] = (start, end, literal)

    # Overlapping quotes cannot establish independent task ownership.
    blocked = set()

    for left_id, left in spans.items():
        for right_id, right in spans.items():
            if left_id == right_id:
                continue

            if left[0] < right[1] and right[0] < left[1]:
                blocked.update((left_id, right_id))

    return targets, {
        template_id: quote
        for template_id, (_, _, quote) in spans.items()
        if template_id not in blocked
    }


def extract_scoped_consultation_information(converted):
    """Extract explicit consultation facts from isolated task quotes."""

    turn_id = converted["turn_id"]
    targets, quotes = scoped_targets(converted)
    observations = []

    for template_id, quote in quotes.items():
        common = extract_inputs(quote, turn_id)
        specific = extract(quote, template_id)

        if template_id in {"maintain_and_add", "contract_switch"}:
            from agent.consultation.scope import contract_inputs
            from agent.supervisor.services.contract_intake import extract_report
            specific.update(contract_inputs(quote, turn_id))
            report = extract_report(quote, turn_id) or {}
            if report.get("reported_name"):
                specific["contract_name"] = {
                    "value": report["reported_name"],
                    "quote": report["reported_name"],
                    "source": "user_reported",
                }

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
                or occurrences(evidence, quote) != 1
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
