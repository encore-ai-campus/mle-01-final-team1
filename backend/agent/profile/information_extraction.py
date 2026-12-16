from agent.profile.extraction_contracts import (
    ExtractedInformation,
    ExtractionResult,
    UnresolvedIncomeCandidate,
)
from agent.profile.extraction_validation import (
    validate_extraction_result,
)
from agent.profile.income_candidates import (
    extract_income_candidates,
)
from agent.profile.basic_profile_candidates import (
    extract_basic_profile_candidates,
)
from agent.profile.financial_profile_candidates import (
    extract_financial_profile_candidates,
)
from agent.profile.contract_validation import (
    require_string,
)


def extract_rule_information(
    text: str,
    *,
    turn_id: str,
) -> ExtractionResult:
    """규칙 기반 정보 추출 결과를 공통 계약으로 변환한다."""

    require_string(text, "user_text")
    require_string(turn_id, "turn_id")

    information: list[ExtractedInformation] = []
    unresolved: list[UnresolvedIncomeCandidate] = []

    # 1. 소득 후보 추출
    income_candidates = extract_income_candidates(text)

    for candidate in income_candidates:
        field = candidate["target_field"]

        if candidate["status"] == "resolved":
            information.append({
                "field": field,
                "raw_value": candidate["amount_krw"],
                "quote": candidate["raw_text"],
                "method": "rule",
                "subject": "unknown",
                "context": "unknown",
                "assertion": "unknown",
                "turn_id": turn_id,
            })

        else:
            unresolved.append({
                "type": "income",
                "period": candidate["period"],
                "raw_amount": candidate["raw_amount"],
                "amount_krw": candidate["amount_krw"],
                "tax_basis": candidate["tax_basis"],
                "quote": candidate["raw_text"],
                "method": "rule",
                "turn_id": turn_id,
                "reason": candidate["reason"],
            })

    # 2. 기본 프로필 후보 추출
    basic_candidates = extract_basic_profile_candidates(text)

    # 3. 금융 프로필 후보 추출
    financial_candidates = extract_financial_profile_candidates(text)

    # 4. 공통 정보 추출 계약으로 변환
    for candidate in basic_candidates + financial_candidates:
        information.append({
            "field": candidate["field"],
            "raw_value": candidate["raw_value"],
            "quote": candidate["quote"],
            "method": "rule",
            "subject": "unknown",
            "context": "unknown",
            "assertion": "unknown",
            "turn_id": turn_id,
        })

    # 5. 전체 추출 결과 구성
    result: ExtractionResult = {
        "status": "partial" if unresolved else "completed",
        "information": information,
        "unresolved_candidates": unresolved,
    }

    if unresolved:
        result["reason"] = "unresolved_income_information"

    # 6. 공통 계약 검증
    validate_extraction_result(
        result,
        user_text=text,
        turn_id=turn_id,
    )

    return result