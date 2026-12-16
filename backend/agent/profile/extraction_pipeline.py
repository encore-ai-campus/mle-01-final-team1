from typing import TypedDict

from agent.profile.information_fields import resolve_information_field

from agent.profile.extraction_contracts import (
    ExtractionResult,
    NormalizedInformation,
)
from agent.profile.information_extraction import (
    extract_rule_information,
)
from agent.profile.fallback_extractor import (
    FallbackModel,
    supplement_extracted_information,
)
from agent.profile.fallback_extraction_contracts import (
    FallbackExtractionResult,
)
from agent.profile.context_classifier import (
    ClassificationModel,
    classify_extracted_information,
)
from agent.profile.context_classification_contracts import (
    ClassificationResult,
)
from agent.profile.information_normalizer import (
    normalize_extracted_information,
)
from agent.profile.evidence_validation import (
    EvidenceResult,
    verify_normalized_information,
)


class ProcessedInformation(TypedDict):
    information: NormalizedInformation
    evidence: EvidenceResult


class ExtractionPipelineResult(TypedDict):
    extraction: ExtractionResult
    fallback: FallbackExtractionResult
    classification: ClassificationResult
    processed_information: list[ProcessedInformation]


def run_extraction_pipeline(
    user_text: str,
    *,
    turn_id: str,
    classification_model: ClassificationModel,
    fallback_model: FallbackModel | None = None,
    allowed_fields: list[str] | None = None,
) -> ExtractionPipelineResult:
    """Extract, classify, normalize and verify information."""

    # 1. Rule-based extraction
    extraction = extract_rule_information(
        user_text,
        turn_id=turn_id,
    )

    # 2. Supplemental extraction
    fallback: FallbackExtractionResult = {
        "status": "skipped",
        "candidates": [],
    }

    if fallback_model is not None:
        extraction, fallback = supplement_extracted_information(
            user_text,
            extraction,
            turn_id=turn_id,
            model=fallback_model,
            allowed_fields=allowed_fields,
        )

    for item in extraction["information"]:
        item["field"] = resolve_information_field(
            item["field"]
        )["field"]

    # 3. Context classification
    extraction, classification = classify_extracted_information(
        user_text,
        extraction,
        turn_id=turn_id,
        model=classification_model,
    )

    # 4. Information normalization
    normalized = normalize_extracted_information(
        extraction,
        user_text=user_text,
        turn_id=turn_id,
    )

    # 5. Evidence verification
    evidence = verify_normalized_information(
        normalized,
        user_text=user_text,
        turn_id=turn_id,
    )

    # 6. Combine information with its evidence result
    processed_information: list[ProcessedInformation] = [
        {
            "information": item,
            "evidence": verification,
        }
        for item, verification in zip(
            normalized,
            evidence,
            strict=True,
        )
    ]

    return {
        "extraction": extraction,
        "fallback": fallback,
        "classification": classification,
        "processed_information": processed_information,
    }
