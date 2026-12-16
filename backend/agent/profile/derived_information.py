from copy import deepcopy
from datetime import date, datetime

from agent.profile.contracts import (
    InformationRequest,
    InformationResult,
)
from agent.profile.contract_validation import (
    validate_information_request,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.information_values import (
    validate_information_value,
)
from agent.profile.result_validation import (
    validate_information_result,
)


def calculate_age(
    birth_date: str | date,
    as_of: date,
) -> int:
    """기준일을 기준으로 만 나이를 계산한다."""

    if type(as_of) is not date:
        raise ValueError("Invalid reference date")

    if isinstance(birth_date, datetime):
        raise ValueError("Birth date must not be datetime")

    if isinstance(birth_date, str):
        born = date.fromisoformat(birth_date)
    elif isinstance(birth_date, date):
        born = birth_date
    else:
        raise ValueError("Invalid birth date")

    if born > as_of:
        raise ValueError("Birth date is after reference date")

    age = (
        as_of.year
        - born.year
        - (
            (as_of.month, as_of.day)
            < (born.month, born.day)
        )
    )

    validate_information_value("age", age)

    return age


def derive_age_information(
    request: InformationRequest,
    birth_date_result: InformationResult,
    *,
    as_of: date,
) -> InformationResult:
    """생년월일 조회 결과를 나이 정보로 변환한다."""

    validate_information_request(request)
    validate_information_result(birth_date_result)

    resolved = resolve_information_field(request["field"])

    if resolved["category"] != "derived":
        raise ValueError("Not a derived field")

    birth_field = resolve_information_field(
        birth_date_result["field"]
    )

    if birth_field["field"] != "basic_profile.birth_date":
        raise ValueError("Birth date information required")

    if request["scope"] != birth_date_result["scope"]:
        raise ValueError("Information scope mismatch")

    if type(as_of) is not date:
        raise ValueError("Invalid reference date")

    result: InformationResult = {
        "field": resolved["field"],
        "scope": deepcopy(request["scope"]),
        "status": birth_date_result["status"],
    }

    if birth_date_result["status"] != "available":
        result["reason"] = "birth_date_not_available"

    else:
        try:
            age = calculate_age(
                birth_date_result["value"],
                as_of,
            )

        except (ValueError, TypeError):
            result["status"] = "invalid"
            result["reason"] = "invalid_birth_date"

        else:
            result["status"] = "available"
            result["value"] = age
            result["source"] = birth_date_result["source"]

    validate_information_result(result)

    return result