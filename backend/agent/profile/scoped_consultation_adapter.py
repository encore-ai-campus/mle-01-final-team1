import re
from copy import deepcopy

from agent.consultation.amounts import _PLAN_NEGATED, complete_numeric_span, DURATION, MONEY, literal_clauses, unsafe_statement
from agent.consultation.amounts import WORD_DURATION, WORD_MONEY, numeric_atoms, nonmonthly_amount, parse_money, parse_months
from agent.consultation.context import extract_inputs
from agent.supervisor.context.intake import extract
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.information_conflict import same_value
from agent.profile.numeric_uncertainty import (
    has_uncertain_numeric_expression, uncertain_spans,
)
from agent.profile.result_validation import (
    validate_information_result,
)
from agent.profile.supervisor_request_adapter import (
    convert_scope,
)
from agent.supervisor.node_planning.registry import REGISTRY


# A cue is unsafe only in a clause that carries a number; see unsafe_statement.
REVISION = r"아니라|아닌데|말고|정정|수정"
UNSAFE_CONTEXT = (
    r"만약|이라면|라면|한다면|"
    r"친구|부모|동생|배우자|타인|"
    r"하지\s*않|하지\s*못|안\s*할"
)
CANCELLED = r"취소|" + _PLAN_NEGATED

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


KINDS = {
    "money": (re.compile(rf'{MONEY}|{WORD_MONEY}'), parse_money),
    "months": (re.compile(rf'{DURATION}|{WORD_DURATION}'), parse_months),
}


def competing_kinds(quote, template_id, fields):
    """Defer competing values for a single role, not separate contract or scenario fields."""
    kinds = [req.kind for field in fields if (req := REQUIREMENTS.get((template_id, field)))]
    return {
        kind for kind, (pattern, parser) in KINDS.items()
        if kinds.count(kind) == 1
        and len({parser(m[0]) for m in pattern.finditer(quote)} - {None}) > 1
    }


def provisional_fields(request):
    """Identify fields where a first-pass match cannot establish task ownership."""
    fields = {}
    for row in request["required_information"] + request["optional_information"]:
        fields.setdefault(row["scope"], set()).add(row["field"])
    for objective in request.get("objectives", []):
        scope = objective["scope"]
        tid = scope.removeprefix("template:")
        names = fields.get(scope, set())
        competing = competing_kinds(objective.get("quote") or "", tid, names)
        for field in names:
            requirement = REQUIREMENTS.get((tid, field))
            if not requirement or requirement.kind not in KINDS:
                continue
            quote = objective.get("quote") or ""
            pattern, _ = KINDS[requirement.kind]
            spans = list(uncertain_spans(quote))
            if (requirement.kind in competing
                    or any(a < m.end() and m.start() < b for m in pattern.finditer(quote) for a, b, _ in spans)
                    or (field in {"monthly_contribution_krw", "additional_monthly_krw"}
                        and any(nonmonthly_amount(quote, m[0]) for m in pattern.finditer(quote)))):
                yield scope, field


def _numeric_projection(match):
    """Normalize only for owner/uncertainty checks. Evidence stays verbatim."""
    money = match[0].endswith("원")
    value = (parse_money if money else parse_months)(match[0])
    return match[0] if value is None else str(value) + ("원" if money else "개월")


def _isolate_source(text, *, semantic):
    """Mask whole atoms, never their digits alone. Retain original coordinates."""
    spans = list(uncertain_spans(text, review_changes=semantic))
    masked = list(text)
    atoms = numeric_atoms(text)
    for a, b in atoms:
        if (not complete_numeric_span(text, a, b, atoms=atoms)
                or any(a < end and start < b for start, end, _ in spans)):
            masked[a:b] = " " * (b - a)
    return "".join(masked)


def scoped_targets(converted, *, semantic=False, offsets=None):
    """Return requested consultation fields and isolated quotes per task.

    An empty result means the message cannot support exact scoped facts.
    """

    text = converted["user_text"]
    objectives = converted["objectives"]

    if not isinstance(objectives, list):
        raise ValueError("Invalid objectives")

    # Literal extraction cannot choose between revisions. The semantic path
    # may review competing values only within one intact objective.
    # Do not expose just one part of an unsupported compound as a complete value.
    if re.search(rf"(?:(?:억|(?<![가-힣])[일이삼사오육칠팔구십백천\d]+)\s+{WORD_MONEY}"
                 rf"|{WORD_DURATION}\s*(?:반|{WORD_DURATION}|\d+\s*(?:개월|달))"
                 rf"|\d+\s*년\s*{WORD_DURATION})", text):
        return {}, {}
    projected = re.sub(rf"{WORD_MONEY}|{WORD_DURATION}", _numeric_projection, text)
    revised = unsafe_statement(projected, r"아니라|아닌데|말고", always=r"정정|수정")
    if revised and (not semantic or len(objectives) != 1):
        return {}, {}
    undecided = {}
    for match in UNDECIDED.finditer(text):
        owners = {obj["scope"] for obj in objectives
                  if isinstance(obj.get("quote"), str) and text.count(obj["quote"]) == 1
                  and text.index(obj["quote"]) <= match.start()
                  and match.end() <= text.index(obj["quote"]) + len(obj["quote"])}
        for owner in owners or {None}:
            undecided.setdefault(owner, set()).add(UNDECIDED_KINDS.get(match["subject"]))

    # A non-local "assume all of this" has no narrower scope to isolate.
    if re.search(r'(?:^|[.!?;\n])\s*가정', text):
        return {}, {}

    # Only isolate a third party when the speaker explicitly switches back.
    source = text
    other = r"친구|부모|동생|배우자|타인"
    switch = re.search(r"(?:[,;.!?]|\n)\s*(?:나는|저는|내가|제가)\s*", text)
    if switch and re.search(other, text[:switch.start()]) and not re.search(
        r"만약|가정|라면|한다면|" + CANCELLED, text[:switch.start()]
    ):
        source = " " * switch.start() + text[switch.start():]
    if unsafe_statement(UNDECIDED.sub(" ", re.sub(rf"{WORD_MONEY}|{WORD_DURATION}", _numeric_projection, source)), UNSAFE_CONTEXT, always=CANCELLED):
        return {}, {}
    # Unowned qualifiers may apply to the entire request.
    outside = source
    for objective in objectives:
        fragment = objective.get("quote") if isinstance(objective, dict) else None
        if isinstance(fragment, str) and fragment and text.count(fragment) == 1:
            pos = text.index(fragment)
            outside = outside[:pos] + " " * len(fragment) + outside[pos + len(fragment):]
    if has_uncertain_numeric_expression(outside) or UNCERTAIN_DURATION.search(outside):
        return {}, {}
    source = _isolate_source(source, semantic=semantic)
    # Word numbers use a length-changing projection only for safety checks.
    if projected != text and (has_uncertain_numeric_expression(projected) or UNCERTAIN_DURATION.search(projected)):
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
        blocked_kinds = undecided.get(None, set()) | undecided.get("template:" + scope["scope_id"], set())
        if requirement and requirement.kind in blocked_kinds:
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
        literal = literal_clauses(source[start:end])
        if offsets is not None:
            offsets[template_id] = start
        if literal.strip(" ,.!?;。\n"):
            spans[template_id] = (start, end, literal)

    if revised:
        for tid, (_, _, quote) in spans.items():
            if not re.search(REVISION, quote):
                return {}, {}
            if not competing_kinds(quote, tid, targets[tid]):
                return {}, {}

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
    text = converted["user_text"]
    offsets = {}
    targets, quotes = scoped_targets(converted, offsets=offsets)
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

        competing = competing_kinds(quote, template_id, targets[template_id])
        for field, request in targets[template_id].items():
            requirement = REQUIREMENTS.get((template_id, field))
            if requirement and requirement.kind in competing:
                continue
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
                or (requirement and requirement.kind in KINDS and not complete_numeric_span(
                    text, start := offsets[template_id] + quote.index(evidence), start + len(evidence)
                ))
                or (field in {"monthly_contribution_krw", "additional_monthly_krw"}
                    and nonmonthly_amount(quote, evidence))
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
