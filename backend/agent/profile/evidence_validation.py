import re
from agent.profile.numeric_uncertainty import (
    has_uncertain_numeric_expression,
)

from typing import Literal, TypedDict

from agent.profile.natural_language_facts import unsafe_korean_age_boundary

from agent.profile.basic_profile_candidates import (
    extract_basic_profile_candidates,
)
from agent.profile.financial_profile_candidates import (
    extract_financial_profile_candidates,
)
from agent.profile.income_candidates import (
    extract_income_candidates,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.information_normalizer import (
    normalize_value,
)
from agent.profile.extraction_validation import (
    validate_normalized_information,
)
from agent.supervisor.contracts import SupervisorContractError


EvidenceStatus = Literal[
    "verified",
    "mismatch",
    "ambiguous",
    "unverified",
    "skipped",
]


class EvidenceResult(TypedDict):
    status: EvidenceStatus
    reason: str


NUMERIC_FIELDS = {
    "basic_profile.age",
    "basic_profile.household_size",
}


def collect_rule_evidence(text: str) -> list[dict]:
    candidates = [
        *extract_basic_profile_candidates(text),
        *extract_financial_profile_candidates(text),
    ]

    for income in extract_income_candidates(text):
        if income["status"] != "resolved":
            continue

        candidates.append({
            "field": income["target_field"],
            "raw_value": income["amount_krw"],
            "quote": income["raw_text"],
        })

    return candidates


def quote_positions(text: str, quote: str) -> list[int]:
    positions = []
    start = 0

    while True:
        index = text.find(quote, start)

        if index == -1:
            return positions

        positions.append(index)
        start = index + 1


def _verify_rule_information_evidence(
    information,
    *,
    user_text: str,
    turn_id: str,
) -> EvidenceResult:
    validate_normalized_information(
        information,
        user_text=user_text,
        turn_id=turn_id,
    )

    if information["status"] != "extracted":
        return {
            "status": "skipped",
            "reason": "normalization_not_completed",
        }

    field = information["field"]
    value = information["value"]
    quote = information["quote"]

    positions = quote_positions(user_text, quote)

    # Without source spans, repeated identical quotes
    # cannot be attributed reliably.
    if len(positions) != 1:
        return {
            "status": "unverified",
            "reason": "non_unique_quote",
        }

    quote_start = positions[0]
    quote_end = quote_start + len(quote)

    if field in NUMERIC_FIELDS and unsafe_korean_age_boundary(
        user_text, quote, quote_start, quote_end,
    ):
        return {"status": "unverified", "reason": "unsafe_numeric_boundary"}

    if field.endswith("_krw"):
        from agent.consultation.amounts import complete_numeric_span
        if not complete_numeric_span(user_text, quote_start, quote_end):
            return {"status": "unverified", "reason": "unsafe_numeric_boundary"}

    # Reject truncated or negative numeric quotes.
    if quote[0].isdigit() and quote_start > 0:
        previous = user_text[quote_start - 1]

        if previous.isdigit() or previous in "-−.,":
            return {
                "status": "unverified",
                "reason": "unsafe_numeric_boundary",
            }

    if quote_end < len(user_text):
        following = user_text[quote_end:]

        if re.match(r"\d|[.,]\d", following):
            return {
                "status": "unverified",
                "reason": "unsafe_numeric_boundary",
            }

    # Numeric evidence must not collapse a range
    # or approximate expression into one exact value.
    if field in NUMERIC_FIELDS or field.endswith("_krw"):
        if has_uncertain_numeric_expression(user_text):
            return {
                "status": "ambiguous",
                "reason": "uncertain_numeric_expression",
            }

    candidates = collect_rule_evidence(user_text)

    matching_values = []

    for candidate in candidates:
        candidate_field = resolve_information_field(
            candidate["field"]
        )["field"]

        if candidate_field != field:
            continue

        candidate_quote = candidate["quote"]
        candidate_positions = quote_positions(
            user_text,
            candidate_quote,
        )

        if len(candidate_positions) != 1:
            continue

        candidate_start = candidate_positions[0]
        candidate_end = candidate_start + len(candidate_quote)

        # Require one evidence span to contain the other.
        # An unrelated occurrence of the same number
        # is not sufficient evidence.
        related = (
            candidate_start <= quote_start
            and quote_end <= candidate_end
        ) or (
            quote_start <= candidate_start
            and candidate_end <= quote_end
        )

        if not related:
            continue

        # For lexical fields a tiny substring is not independent evidence.
        # Preserve recognized aliases (e.g. 서울) inside a longer rule quote,
        # but reject fragments such as 산 inside 부산 or 취준 inside 취준생.
        if field in {
            "basic_profile.region_sido", "basic_profile.employment_status",
            "basic_profile.household_size", "financial_profile.reported_monthly_savings_capacity_krw",
        } and candidate_quote not in quote:
            try:
                rule_value = normalize_value(field, candidate["raw_value"])
            except (ValueError, SupervisorContractError):
                continue
            quote_values = []
            try:
                quote_values.append(normalize_value(field, quote))
            except (ValueError, SupervisorContractError):
                pass
            # A complete predicate without its polite ending is meaningful too.
            # Re-parse the quoted text itself; arbitrary word fragments still fail.
            for quoted in collect_rule_evidence(quote):
                if resolve_information_field(quoted["field"])["field"] != field:
                    continue
                try:
                    quote_values.append(normalize_value(field, quoted["raw_value"]))
                except (ValueError, SupervisorContractError):
                    continue
            if not any(type(v) is type(rule_value) and v == rule_value for v in quote_values):
                continue

        try:
            candidate_value = normalize_value(
                field,
                candidate["raw_value"],
            )
        except (ValueError, SupervisorContractError):
            continue

        matching_values.append(candidate_value)

    if not matching_values:
        return {
            "status": "unverified",
            "reason": "no_matching_rule_evidence",
        }

    if any(
        type(item) is not type(matching_values[0])
        or item != matching_values[0]
        for item in matching_values
    ):
        return {
            "status": "ambiguous",
            "reason": "multiple_evidence_values",
        }

    if (
        type(matching_values[0]) is type(value)
        and matching_values[0] == value
    ):
        return {
            "status": "verified",
            "reason": "rule_evidence_matched",
        }

    return {
        "status": "mismatch",
        "reason": "evidence_value_mismatch",
    }


def verify_information_evidence(information, *, user_text: str, turn_id: str) -> EvidenceResult:
    """Preserve rule proofs; independently check otherwise unsupported LLM facts."""
    evidence = _verify_rule_information_evidence(
        information, user_text=user_text, turn_id=turn_id,
    )
    if (information["method"] == "llm" and information["field"].endswith("_krw")
            and evidence.get("reason") == "uncertain_numeric_expression"):
        # Only a separately grounded, exact role may be used for this consultation.
        # Never turn an ambiguous rule proof into permission to persist.
        from agent.profile.numeric_uncertainty import uncertain_spans
        from agent.profile.semantic_evidence import verify_semantic_evidence
        start = user_text.index(information["quote"])
        end = start + len(information["quote"])
        if not any(a < end and start < b for a, b, _ in uncertain_spans(user_text)):
            proof = verify_semantic_evidence(information, user_text=user_text)
            if proof["status"] == "verified":
                return proof
        return evidence
    if (information["method"] != "llm" or evidence != {
        "status": "unverified", "reason": "no_matching_rule_evidence",
    }):
        return evidence
    from agent.profile.semantic_evidence import verify_semantic_evidence
    independent = verify_semantic_evidence(information, user_text=user_text)
    # Failed boundaries, mismatches and ambiguous legacy evidence are never
    # rescued. A missing semantic proof retains the established refusal contract.
    return independent if independent["status"] != "unverified" else evidence


def verify_normalized_information(
    information_list,
    *,
    user_text: str,
    turn_id: str,
) -> list[EvidenceResult]:
    return [
        verify_information_evidence(
            information,
            user_text=user_text,
            turn_id=turn_id,
        )
        for information in information_list
    ]


