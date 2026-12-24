from copy import deepcopy
import json
import logging
from typing import Any, Callable
from agent.profile.information_fields import resolve_information_field

from agent.profile.extraction_contracts import (
    ExtractionResult,
)
from agent.profile.extraction_validation import (
    validate_extraction_result,
)
from agent.profile.context_classification_contracts import (
    ClassificationRequest,
    ClassificationResult,
)
from agent.profile.context_classification_validation import (
    validate_classification_request,
    validate_classification_response,
)


ClassificationModel = Callable[
    [ClassificationRequest],
    Any,
]
logger = logging.getLogger(__name__)


def _unique_request(request, information):
    """Deduplicate identical uniquely located candidates within this request only.

    Scope and raw value type remain in the key. Different quotes/values/scopes,
    repeated source quotes and non-JSON raw values are never collapsed.
    """
    unique, aliases, seen = [], {}, {}
    for candidate, item in zip(request['candidates'],information,strict=True):
        key = None
        if request['user_text'].count(candidate['quote'])==1:
            try:
                key = json.dumps([resolve_information_field(candidate['field'])['field'],
                    type(candidate['raw_value']).__name__,candidate['raw_value'],candidate['quote'],
                    item.get('scope')],sort_keys=True,ensure_ascii=False,allow_nan=False)
            except (TypeError,ValueError):
                pass
        representative = seen.get(key) if key is not None else None
        if representative is None:
            representative = candidate['candidate_id']
            unique.append(candidate)
            if key is not None:
                seen[key] = representative
        aliases[candidate['candidate_id']] = representative
    if len(unique)<len(information):
        logger.info('profile_classification_deduplicated removed=%d',len(information)-len(unique))
    return {**request,'candidates':unique}, aliases


def build_classification_request(
    user_text: str,
    extraction_result: ExtractionResult,
) -> ClassificationRequest:
    """기존 추출 결과를 LLM 문맥 판단 요청으로 변환한다."""

    candidates = []

    for index, item in enumerate(
        extraction_result["information"],
        start=1,
    ):
        candidates.append({
            "candidate_id": f"c{index}",
            "field": item["field"],
            "raw_value": deepcopy(item["raw_value"]),
            "quote": item["quote"],
        })

    request: ClassificationRequest = {
        "user_text": user_text,
        "candidates": candidates,
    }

    validate_classification_request(request)

    return request


def classify_context(
    request: ClassificationRequest,
    model: ClassificationModel,
) -> ClassificationResult:
    """LLM 문맥 판단을 실행하고 응답을 검증한다."""

    validate_classification_request(request)

    if not request["candidates"]:
        return {
            "status": "skipped",
            "classifications": [],
        }

    try:
        response = model(deepcopy(request))

        validate_classification_response(
            response,
            request,
        )

        return {
            "status": "completed",
            "classifications": deepcopy(
                response["classifications"]
            ),
        }

    except Exception:
        return {
            "status": "failed",
            "classifications": [],
        }


def classify_extracted_information(
    user_text: str,
    extraction_result: ExtractionResult,
    *,
    turn_id: str,
    model: ClassificationModel,
) -> tuple[ExtractionResult, ClassificationResult]:
    """추출 결과에 검증된 문맥 판단 결과를 병합한다."""

    validate_extraction_result(
        extraction_result,
        user_text=user_text,
        turn_id=turn_id,
    )

    result = deepcopy(extraction_result)

    # 이전 판단이 남아 있더라도 현재 판단 전에는
    # 신뢰하지 않는다.
    for item in result["information"]:
        item["subject"] = "unknown"
        item["context"] = "unknown"
        item["assertion"] = "unknown"

    request = build_classification_request(
        user_text,
        result,
    )

    unique_request, aliases = _unique_request(request,result['information'])
    classification_result = classify_context(
        unique_request,
        model,
    )

    if classification_result["status"] == "completed":
        unique_labels = {x['candidate_id']:x for x in classification_result['classifications']}
        classification_result = {**classification_result,'classifications':[
            {**unique_labels[aliases[x['candidate_id']]],'candidate_id':x['candidate_id']}
            for x in request['candidates']]}
        validate_classification_response({'classifications':classification_result['classifications']},request)
        classifications = {
            item["candidate_id"]: item
            for item in classification_result[
                "classifications"
            ]
        }

        for index, item in enumerate(
            result["information"],
            start=1,
        ):
            candidate_id = f"c{index}"
            classification = classifications[candidate_id]

            item["subject"] = classification["subject"]
            item["context"] = classification["context"]
            item["assertion"] = classification["assertion"]

    validate_extraction_result(
        result,
        user_text=user_text,
        turn_id=turn_id,
    )

    return result, classification_result
