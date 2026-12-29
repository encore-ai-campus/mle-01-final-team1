import re
from copy import deepcopy

from agent.consultation.amounts import OTHER_OWNER, _PLAN_NEGATED, complete_numeric_span, DURATION, MONEY, literal_clauses, unsafe_statement
from agent.consultation.amounts import WORD_DURATION, WORD_MONEY, numeric_atoms, nonmonthly_amount, parse_money, parse_months
from agent.consultation.context import extract_inputs
from agent.consultation.reference_budget import (
    candidates as reference_budget_candidates,
    single_savings_objective,
)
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
    rf"{OTHER_OWNER}|"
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


def provisional_fields(request, *, facts=None):
    """Identify fields where a first-pass match cannot establish task ownership."""
    fields = {}
    for row in request["required_information"] + request["optional_information"]:
        fields.setdefault(row["scope"], set()).add(row["field"])
    objectives = request.get("objectives", [])
    text = request.get("user_query") or ""
    unowned_review = unresolved_condition(outside_objectives(text, objectives))
    unowned_review |= bool(UNBOUND_ASSUMPTION.search(text))
    for objective in objectives:
        scope = objective["scope"]
        tid = scope.removeprefix("template:")
        names = fields.get(scope, set())
        quote = objective.get("quote") or ""
        competing = competing_kinds(quote, tid, names)
        spans = list(uncertain_spans(quote))
        # Defer a current heuristic only when its own evidence needs review.
        # A condition attached to another clause is not a property of every field.
        literal = literal_plan_source(quote)
        if single_savings_objective(request.get("objectives", []), request.get("user_query") or quote):
            spans.extend((a, b, "reference_budget") for a, b, _ in reference_budget_candidates(quote))
        for field in names:
            requirement = REQUIREMENTS.get((tid, field))
            if not requirement or requirement.kind not in KINDS:
                continue
            pattern, _ = KINDS[requirement.kind]
            matches = list(pattern.finditer(quote))
            evidence = ((facts or {}).get(field) or {}).get("quote")
            if isinstance(evidence, str) and evidence and quote.count(evidence) == 1:
                start = quote.index(evidence)
                contextual = literal[start:start + len(evidence)] != evidence
            else:
                # Missing or repeated provenance cannot identify a unique role.
                contextual = any(literal[m.start():m.end()] != m[0] for m in matches)
            if ((unowned_review and matches) or contextual
                    or requirement.kind in competing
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
    # Map uncertainty in the normalized reading back to original characters.
    # An approximate Korean amount must not erase an independent exact term.
    words = list(re.finditer(rf"{WORD_MONEY}|{WORD_DURATION}", text))
    if words:
        parts, positions, cursor = [], [], 0
        for word in words:
            parts.append(text[cursor:word.start()])
            positions.extend(range(cursor, word.start()))
            normalized = _numeric_projection(word)
            parts.append(normalized)
            positions.extend([word.start()] * len(normalized))
            cursor = word.end()
        parts.append(text[cursor:])
        positions.extend(range(cursor, len(text)))
        for a, b, kind in uncertain_spans("".join(parts), review_changes=semantic):
            spans.append((positions[a], positions[b-1] + 1, kind))
    masked = list(text)
    atoms = numeric_atoms(text)
    for a, b in atoms:
        if (not complete_numeric_span(text, a, b, atoms=atoms)
                or any(a < end and start < b for start, end, _ in spans)):
            masked[a:b] = "·" * (b - a)
    return "".join(masked)


def shared_term(text, objectives):
    """One expressly common horizon, never shared money or a profile update."""
    if len(objectives) != 2 or {o.get("scope") for o in objectives} != {
        "template:saving_recommendation", "template:deposit_allocation"
    }:
        return None
    if any(not o.get("quote") or text.count(o["quote"]) != 1 for o in objectives):
        return None
    periods = list(KINDS["months"][0].finditer(text))
    if len(periods) != 1 or re.search(UNSAFE_CONTEXT + "|" + CANCELLED + "|" + REVISION, text):
        return None
    period = periods[0]
    if not complete_numeric_span(text, *period.span()) or not parse_months(period[0]):
        return None
    # Limit the quantifier to the duration itself, not a nearby account or sum.
    before, after = text[:period.start()], text[period.end():]
    if not re.search(r"(?:^|[,.;!?\n])\s*(?:둘\s*다|두\s*상품\s*모두|공통(?:으로)?|모두)"
                     r"\s*(?:(?:가입\s*)?기간(?:은|을|이)?\s*)?$", before):
        return None
    if not re.match(r"\s*(?:(?:으로|로)\s*(?:해\s*줘|할게요|부탁해요|설정해\s*줘)?|입니다|씩)?"
                    r"\s*(?:$|[,.!?;\n])", after):
        return None
    return period[0]


CONDITIONAL_CUES = r"만약|이라면|라면|한다면"
UNBOUND_ASSUMPTION = re.compile(r"(?:^|[.!?;\n])\s*가정")


def unresolved_condition(text):
    """Retain the existing conservative check for the literal path only."""
    projected = re.sub(rf"{WORD_MONEY}|{WORD_DURATION}", _numeric_projection, text)
    return bool(unsafe_statement(UNDECIDED.sub(" ", projected), CONDITIONAL_CUES))


def literal_plan_source(text):
    """Use the existing literal grammar; defer unresolved conditions to the model.

    An assumption clause is isolated by the existing literal_clauses helper.
    Other conditional expressions may bind across clauses: do not guess their
    scope in the literal path. The semantic path keeps the original context.
    """
    if unresolved_condition(text):
        return " " * len(text)
    return literal_clauses(text)


def needs_plan_review(text):
    """Whether existing literal extraction withheld any context."""
    return literal_plan_source(text) != text


def outside_objectives(text, objectives, *, source=None):
    """Keep coordinates while isolating text not owned by an objective."""
    outside = text if source is None else source
    for objective in objectives:
        fragment = objective.get("quote") if isinstance(objective, dict) else None
        if isinstance(fragment, str) and fragment and text.count(fragment) == 1:
            pos = text.index(fragment)
            outside = outside[:pos] + " " * len(fragment) + outside[pos + len(fragment):]
    return outside


def scoped_targets(converted, *, semantic=False, offsets=None, review_scopes=None):
    """Return requested consultation fields and isolated quotes per task.

    An empty result means the message cannot support exact scoped facts.
    """

    text = converted["user_text"]
    objectives = converted["objectives"]

    if not isinstance(objectives, list):
        raise ValueError("Invalid objectives")

    # Do not expose just one part of an unsupported compound as a complete value.
    if re.search(rf"(?:(?:억|(?<![가-힣])[일이삼사오육칠팔구십백천\d]+)\s+{WORD_MONEY}"
                 rf"|{WORD_DURATION}\s*(?:반|{WORD_DURATION}|\d+\s*(?:개월|달))"
                 rf"|\d+\s*년\s*{WORD_DURATION})", text):
        return {}, {}
    projected = re.sub(rf"{WORD_MONEY}|{WORD_DURATION}", _numeric_projection, text)
    revised = unsafe_statement(projected, r"아니라|아닌데|말고", always=r"정정|수정")
    undecided = {}
    for match in UNDECIDED.finditer(text):
        owners = {obj["scope"] for obj in objectives
                  if isinstance(obj.get("quote"), str) and text.count(obj["quote"]) == 1
                  and text.index(obj["quote"]) <= match.start()
                  and match.end() <= text.index(obj["quote"]) + len(obj["quote"])}
        for owner in owners or {None}:
            undecided.setdefault(owner, set()).add(UNDECIDED_KINDS.get(match["subject"]))

    # A non-local "assume all of this" has no narrower scope to isolate.
    if not semantic and UNBOUND_ASSUMPTION.search(text):
        return {}, {}

    # Only isolate a third party when the speaker explicitly switches back.
    source = text
    switch = re.search(r"(?:[,;.!?]|\n)\s*(?:나는|저는|내가|제가)\s*", text)
    if switch and re.search(OTHER_OWNER, text[:switch.start()]) and not re.search(
        r"만약|가정|라면|한다면|" + CANCELLED, text[:switch.start()]
    ):
        source = " " * switch.start() + text[switch.start():]
    checked = re.sub(rf"{WORD_MONEY}|{WORD_DURATION}", _numeric_projection, source)
    reviewed = UNDECIDED.sub(" ", checked)
    # Explicit cancellation/ownership remains a hard boundary. Conditional
    # context is a literal-review hint, not a field or objective-wide veto.
    hard_context = rf"{OTHER_OWNER}|하지\s*않|하지\s*못|안\s*할"
    if unsafe_statement(reviewed, hard_context, always=CANCELLED):
        return {}, {}
    # Unowned qualifiers may apply to the entire request. Leave them for
    # semantic review instead of committing a deterministic interpretation.
    outside = outside_objectives(text, objectives, source=source)
    outside_review = needs_plan_review(outside)
    # Outside uncertainty prevents deterministic ownership inference. In semantic
    # mode the whole text remains context; only complete, task-owned scalar
    # candidates are eligible. Never mask an unrelated objective wholesale.
    outside_uncertainty = bool(has_uncertain_numeric_expression(outside) or UNCERTAIN_DURATION.search(outside))
    if (outside_uncertainty or unresolved_condition(outside)) and not semantic:
        return {}, {}
    source = _isolate_source(source, semantic=semantic)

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
    boundaries = {}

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

        if template_id in boundaries:
            raise ValueError("Duplicate objective scope")

        # A separate hypothetical clause must not overwrite an actual holding.
        # Keep decimal points and thousands separators inside numeric quotes.
        # Only the literal path masks conditional clauses. The model sees
        # all eligible task-scoped numeric candidates, not a phrase allowlist.
        literal = source[start:end] if semantic else literal_plan_source(source[start:end])
        if review_scopes is not None and (outside_review or outside_uncertainty
                                          or needs_plan_review(text[start:end])):
            review_scopes.add(template_id)
        if offsets is not None:
            offsets[template_id] = start
        # An unresolved or fully masked objective still owns its source interval.
        # Do not transfer overlapping evidence into a different objective.
        boundaries[template_id] = (start, end, literal)
        if literal.strip(" ,.!?;。\n"):
            spans[template_id] = boundaries[template_id]
    if revised:
        # A correction in one task does not invalidate a separate objective.
        # Do not infer ownership when the correction is outside all objectives.
        if re.search(REVISION, outside):
            return {}, {}
        for tid, (_, _, quote) in list(spans.items()):
            if re.search(REVISION, quote) and (
                not semantic or not competing_kinds(quote, tid, targets[tid])
            ):
                del spans[tid]

    # Intersections do not prove ownership. Keep exclusive numeric evidence.
    isolated = {}
    for left_id, left in spans.items():
        chars = list(left[2])
        for right_id, right in boundaries.items():
            if left_id == right_id:
                continue
            a, b = max(left[0], right[0]), min(left[1], right[1])
            if a < b:
                chars[a-left[0]:b-left[0]] = " " * (b-a)
        fragment = "".join(chars)
        if fragment.strip():
            isolated[left_id] = fragment
    return targets, isolated


def extract_scoped_consultation_information(converted):
    """Extract explicit consultation facts from isolated task quotes."""

    turn_id = converted["turn_id"]
    text = converted["user_text"]
    offsets = {}
    targets, quotes = scoped_targets(converted, offsets=offsets)
    observations = []
    shared = shared_term(text, converted["objectives"]) if len(quotes) == 2 else None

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

            if shared and field == "term_months":
                candidates = [{"value": parse_months(shared), "quote": shared}]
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
            common_term = shared and field == "term_months"
            owner = text if common_term else quote
            offset = 0 if common_term else offsets[template_id]

            if (
                not isinstance(evidence, str)
                or not evidence.strip()
                or len(evidence) > 500
                or evidence not in owner
                or occurrences(evidence, owner) != 1
                or (requirement and requirement.kind in KINDS and not complete_numeric_span(
                    text, start := offset + owner.index(evidence), start + len(evidence)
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
