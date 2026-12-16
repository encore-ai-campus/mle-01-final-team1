from agent.profile.contract_validation import (
    require_object,
    require_string,
    validate_keys,
    validate_scope,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.consultation.amounts import parse_money


class ExtractionContractError(ValueError):
    """정보 추출 계약 위반."""
    pass


METHODS = {"rule", "llm"}

SUBJECTS = {"self", "other", "unknown"}

CONTEXTS = {
    "actual",
    "consultation",
    "hypothetical",
    "unknown",
}

ASSERTIONS = {
    "statement",
    "correction",
    "negation",
    "question",
    "unknown",
}

RESULT_STATUSES = {
    "completed",
    "partial",
    "failed",
}

REQUIRED_FIELDS = {
    "field",
    "raw_value",
    "quote",
    "method",
    "subject",
    "context",
    "assertion",
    "turn_id",
}

OPTIONAL_FIELDS = {"scope"}


def validate_choice(value, allowed, name):
    """허용된 분류 값인지 검증한다."""

    if not isinstance(value, str) or value not in allowed:
        raise ExtractionContractError(
            f"Invalid {name}"
        )


def validate_extracted_information(
    information,
    *,
    user_text: str,
    turn_id: str,
):
    """개별 정보 추출 결과를 검증한다."""

    require_string(user_text, "user_text")
    require_string(turn_id, "turn_id")

    require_object(information, "information")

    validate_keys(
        information,
        REQUIRED_FIELDS,
        OPTIONAL_FIELDS,
        label="information",
    )

    # 1. 지원하는 정보 필드인지 검증
    try:
        resolve_information_field(information["field"])
    except ValueError as exc:
        raise ExtractionContractError(
            "Unknown information field"
        ) from exc

    # 2. 추출 값 존재 여부
    if information["raw_value"] is None:
        raise ExtractionContractError(
            "Missing raw value"
        )

    if (
        isinstance(information["raw_value"], str)
        and not information["raw_value"].strip()
    ):
        raise ExtractionContractError(
            "Empty raw value"
        )

    # 3. 실제 사용자 원문에 근거가 있는지 검증
    quote = information["quote"]

    require_string(quote, "quote")

    if quote not in user_text:
        raise ExtractionContractError(
            "Quote not found in user message"
        )

    # 4. 정보 분류 검증
    validate_choice(
        information["method"],
        METHODS,
        "method",
    )

    validate_choice(
        information["subject"],
        SUBJECTS,
        "subject",
    )

    validate_choice(
        information["context"],
        CONTEXTS,
        "context",
    )

    validate_choice(
        information["assertion"],
        ASSERTIONS,
        "assertion",
    )

    # 5. 현재 발화에서 추출한 정보인지 검증
    require_string(
        information["turn_id"],
        "information.turn_id",
    )

    if information["turn_id"] != turn_id:
        raise ExtractionContractError(
            "Turn ID mismatch"
        )

    # 6. Scope가 있다면 기존 계약으로 검증
    if "scope" in information:
        validate_scope(information["scope"])

def validate_unresolved_candidate(
    candidate,
    *,
    user_text: str,
    turn_id: str,
):
    """필드가 확정되지 않은 소득 후보를 검증한다."""

    require_string(user_text, "user_text")
    require_string(turn_id, "turn_id")
    require_object(candidate, "unresolved_candidate")

    validate_keys(
        candidate,
        {
            "type",
            "period",
            "raw_amount",
            "amount_krw",
            "tax_basis",
            "quote",
            "method",
            "turn_id",
            "reason",
        },
        set(),
        label="unresolved_candidate",
    )

    validate_choice(
        candidate["type"],
        {"income"},
        "candidate.type",
    )

    validate_choice(
        candidate["period"],
        {"monthly", "annual"},
        "candidate.period",
    )

    validate_choice(
        candidate["tax_basis"],
        {"net", "gross", "unknown"},
        "candidate.tax_basis",
    )

    validate_choice(
        candidate["method"],
        METHODS,
        "candidate.method",
    )

    validate_choice(
        candidate["reason"],
        {
            "unknown_tax_basis",
            "conflicting_tax_basis",
            "unsupported_income_type",
            "invalid_income_amount",
        },
        "candidate.reason",
    )

    # 1. 원문 근거 검증
    quote = candidate["quote"]
    raw_amount = candidate["raw_amount"]

    require_string(quote, "candidate.quote")
    require_string(raw_amount, "candidate.raw_amount")

    if quote not in user_text:
        raise ExtractionContractError(
            "Candidate quote not found in user message"
        )

    if raw_amount not in quote:
        raise ExtractionContractError(
            "Raw amount not found in candidate quote"
        )

    # 2. 현재 발화 ID 검증
    require_string(
        candidate["turn_id"],
        "candidate.turn_id",
    )

    if candidate["turn_id"] != turn_id:
        raise ExtractionContractError(
            "Candidate turn ID mismatch"
        )

    # 3. 금액 검증
    amount = candidate["amount_krw"]
    parsed_amount = parse_money(raw_amount)

    if amount is not None:
        if type(amount) is not int or amount < 0:
            raise ExtractionContractError(
                "Invalid candidate amount"
            )

    if amount != parsed_amount:
        raise ExtractionContractError(
            "Candidate amount does not match raw amount"
        )

    # 4. 불명확한 이유와 데이터의 일관성 검증
    reason = candidate["reason"]
    basis = candidate["tax_basis"]
    period = candidate["period"]

    if reason == "invalid_income_amount":
        if amount is not None:
            raise ExtractionContractError(
                "Invalid amount candidate must have no amount"
            )
        return

    if amount is None:
        raise ExtractionContractError(
            "Candidate amount is required"
        )

    if reason in {
        "unknown_tax_basis",
        "conflicting_tax_basis",
    }:
        if basis != "unknown":
            raise ExtractionContractError(
                "Unresolved tax basis must be unknown"
            )

    elif reason == "unsupported_income_type":
        if (period, basis) not in {
            ("monthly", "gross"),
            ("annual", "net"),
        }:
            raise ExtractionContractError(
                "Invalid unsupported income type"
            )


def validate_extraction_result(
    result,
    *,
    user_text: str,
    turn_id: str,
):
    """전체 정보 추출 결과를 검증한다."""

    require_string(user_text, "user_text")
    require_string(turn_id, "turn_id")

    require_object(result, "extraction_result")

    validate_keys(
        result,
        {"status", "information"},
        {"reason", "unresolved_candidates"},
        label="extraction_result",
    )

    validate_choice(
        result["status"],
        RESULT_STATUSES,
        "status",
    )

    information = result["information"]
    unresolved = result.get(
        "unresolved_candidates",
        [],
    )

    if not isinstance(information, list):
        raise ExtractionContractError(
            "Information must be a list"
        )

    if not isinstance(unresolved, list):
        raise ExtractionContractError(
            "Unresolved candidates must be a list"
        )

    if "reason" in result:
        require_string(result["reason"], "reason")

    # 실패한 결과에는 추출 정보를 포함하지 않는다.
    if result["status"] == "failed":
        if information or unresolved:
            raise ExtractionContractError(
                "Failed extraction cannot contain information"
            )

    # 불명확한 후보가 있다면 부분 완료 상태여야 한다.
    if unresolved and result["status"] != "partial":
        raise ExtractionContractError(
            "Unresolved candidates require partial status"
        )

    for item in information:
        validate_extracted_information(
            item,
            user_text=user_text,
            turn_id=turn_id,
        )

    for candidate in unresolved:
        validate_unresolved_candidate(
            candidate,
            user_text=user_text,
            turn_id=turn_id,
        )

NORMALIZED_STATUSES = {
    "extracted",
    "ambiguous",
    "invalid",
    "conflict",
}


def validate_normalized_information(
    information,
    *,
    user_text: str,
    turn_id: str,
):
    """Validate normalized information."""

    from agent.profile.information_values import (
        validate_information_value,
    )
    from agent.supervisor.contracts import (
        SupervisorContractError,
    )

    require_string(user_text, "user_text")
    require_string(turn_id, "turn_id")
    require_object(information, "normalized_information")

    validate_keys(
        information,
        {
            "field",
            "status",
            "quote",
            "method",
            "subject",
            "context",
            "assertion",
            "turn_id",
        },
        {"value", "scope", "reason"},
        label="normalized_information",
    )

    # 1. Canonical field
    try:
        canonical_field = resolve_information_field(
            information["field"]
        )["field"]
    except ValueError as exc:
        raise ExtractionContractError(
            "Unknown information field"
        ) from exc

    if information["field"] != canonical_field:
        raise ExtractionContractError(
            "Canonical field required"
        )

    # 2. Status
    status = information["status"]

    validate_choice(
        status,
        NORMALIZED_STATUSES,
        "status",
    )

    # 3. Value and status consistency
    if status == "extracted":
        if "value" not in information:
            raise ExtractionContractError(
                "Normalized value required"
            )

        if "reason" in information:
            raise ExtractionContractError(
                "Successful normalization cannot contain reason"
            )

        try:
            validate_information_value(
                canonical_field,
                information["value"],
            )
        except (ValueError, SupervisorContractError) as exc:
            raise ExtractionContractError(
                "Invalid normalized value"
            ) from exc

    else:
        if "value" in information:
            raise ExtractionContractError(
                "Unresolved information cannot contain value"
            )

        require_string(
            information.get("reason"),
            "reason",
        )

    # 4. Original evidence
    require_string(information["quote"], "quote")

    if information["quote"] not in user_text:
        raise ExtractionContractError(
            "Quote not found in user message"
        )

    # 5. Classification
    validate_choice(
        information["method"],
        METHODS,
        "method",
    )

    validate_choice(
        information["subject"],
        SUBJECTS,
        "subject",
    )

    validate_choice(
        information["context"],
        CONTEXTS,
        "context",
    )

    validate_choice(
        information["assertion"],
        ASSERTIONS,
        "assertion",
    )

    # 6. Turn ID
    require_string(
        information["turn_id"],
        "information.turn_id",
    )

    if information["turn_id"] != turn_id:
        raise ExtractionContractError(
            "Turn ID mismatch"
        )

    # 7. Scope
    if "scope" in information:
        validate_scope(information["scope"])
