from copy import deepcopy
from typing import Literal, TypedDict

from agent.profile.extraction_pipeline import (
    ProcessedInformation,
)
from agent.profile.extraction_contracts import (
    NormalizedInformation,
)
from agent.profile.information_fields import (
    resolve_information_field,
)


ResolutionStatus = Literal[
    "profile_candidate",
    "consultation_only",
    "temporary_only",
    "needs_clarification",
    "ignored",
]


class ResolvedCandidate(TypedDict):
    information: NormalizedInformation
    status: ResolutionStatus
    reason: str


# Initial conservative allowlist.
# Being eligible here does not authorize a DB write.
PROFILE_CANDIDATE_FIELDS = frozenset({
    "basic_profile.birth_date",
    "basic_profile.region_sido",
    "basic_profile.region_sigungu",
    "basic_profile.household_size",
    "basic_profile.employment_status",
    "basic_profile.has_regular_income",
    "basic_profile.owns_home",
    "basic_profile.marital_status",
    "financial_profile.monthly_net_income_krw",
    "financial_profile.annual_gross_income_krw",
    "financial_profile.monthly_living_expenses_krw",
    "financial_profile.reported_monthly_savings_capacity_krw",
    "financial_profile.total_assets_krw",
    "financial_profile.available_assets_krw",
    "financial_profile.total_debt_krw",
    "financial_profile.monthly_debt_payment_krw",
})


def resolve_processed_information(
    processed: ProcessedInformation,
) -> ResolvedCandidate:
    information = deepcopy(processed["information"])
    evidence = processed["evidence"]

    def result(
        status: ResolutionStatus,
        reason: str,
    ) -> ResolvedCandidate:
        return {
            "information": information,
            "status": status,
            "reason": reason,
        }

    # 1. Information about another person.
    if information["subject"] == "other":
        return result(
            "ignored",
            "other_subject",
        )

    # 2. Questions and negated candidates are not facts.
    if information["assertion"] in {
        "question", "negation",
    }:
        return result(
            "ignored",
            "not_asserted_fact",
        )

    # 3. Unsuccessful normalization.
    if information["status"] != "extracted":
        return result(
            "needs_clarification",
            "normalization_unresolved",
        )

    # 4. Evidence must be independently checked.
    if evidence["status"] != "verified":
        return result(
            "needs_clarification",
            "evidence_not_verified",
        )

    # 5. Unknown subject, context or assertion.
    if (
        information["subject"] != "self"
        or information["context"] == "unknown"
        or information["assertion"] == "unknown"
    ):
        return result(
            "needs_clarification",
            "context_unresolved",
        )

    # 6. Hypothetical information.
    if information["context"] == "hypothetical":
        return result(
            "temporary_only",
            "hypothetical_information",
        )

    # 7. Current consultation conditions.
    if information["context"] == "consultation":
        return result(
            "consultation_only",
            "consultation_information",
        )

    # 8. Corrections need conflict resolution first.
    if information["assertion"] == "correction":
        return result(
            "needs_clarification",
            "correction_requires_resolution",
        )

    # 9. Only actual statements can become profile candidates.
    if (
        information["context"] != "actual"
        or information["assertion"] != "statement"
    ):
        return result(
            "needs_clarification",
            "unsupported_context",
        )

    field = resolve_information_field(
        information["field"]
    )["field"]

    # 10. Self-reported age is not a persistent DB field.
    if field == "basic_profile.age":
        return result(
            "consultation_only",
            "self_reported_age",
        )

    # 11. Permanent profile candidates.
    # The new semantic path proves consultation use only. Existing write
    # eligibility and allow_save handling remain owned by the old pipeline.
    from agent.profile.semantic_evidence import CONSULTATION_VERIFIED, CONSULTATION_ONLY_REASON
    if evidence["reason"] == CONSULTATION_VERIFIED:
        return result("consultation_only", CONSULTATION_ONLY_REASON)

    if field in PROFILE_CANDIDATE_FIELDS:
        return result(
            "profile_candidate",
            "actual_self_reported_information",
        )

    return result(
        "needs_clarification",
        "unsupported_profile_field",
    )


def resolve_processed_candidates(
    processed_information: list[ProcessedInformation],
) -> list[ResolvedCandidate]:
    return [
        resolve_processed_information(item)
        for item in processed_information
    ]
