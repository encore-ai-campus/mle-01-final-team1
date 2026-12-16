from copy import deepcopy
from typing import Any, Callable

from agent.profile.contracts import (
    InformationRequest,
    InformationResult,
)
from agent.profile.information_fields import resolve_information_field
from agent.profile.information_values import validate_information_value
from agent.profile.contract_validation import validate_information_request
from agent.profile.result_validation import validate_information_result


def read_profile_information(
    requests: list[InformationRequest],
    get_profile_fields: Callable[[list[str]], dict[str, Any]],
) -> list[InformationResult]:
    """Profile DB 조회 결과를 신규 정보 계약으로 변환한다."""

    targets = []

    # 1. 조회 대상 검증
    for request in requests:
        validate_information_request(request)

        resolved = resolve_information_field(request["field"])
        field = resolved["field"]
        category = resolved["category"]

        if category != "profile":
            raise ValueError(
                f"Not a profile DB field: {field}"
            )

        targets.append((field, request["scope"]))

    if not targets:
        return []

    # 2. 동일 필드 중복 조회 방지
    fields = list(dict.fromkeys(
        field for field, _ in targets
    ))

    # 3. 기존 Profile DB 서비스 호출
    try:
        profile = get_profile_fields(fields)
    except Exception:
        return [
            {
                "field": field,
                "scope": deepcopy(scope),
                "status": "failed",
                "reason": "profile_read_failed",
            }
            for field, scope in targets
        ]

    results: list[InformationResult] = []

    # 4. 조회 결과 변환
    for field, scope in targets:
        domain, name = field.split(".", 1)

        result: InformationResult = {
            "field": field,
            "scope": deepcopy(scope),
            "status": "not_loaded",
        }

        if not isinstance(profile, dict):
            result["status"] = "failed"
            result["reason"] = "invalid_profile_response"

        else:
            domain_data = profile.get(domain, {})

            if not isinstance(domain_data, dict):
                result["status"] = "invalid"
                result["reason"] = "invalid_profile_domain"

            elif name not in domain_data:
                result["status"] = "not_loaded"

            elif domain_data[name] is None:
                result["status"] = "missing"
                result["source"] = "profile_db"

            else:
                value = domain_data[name]

                try:
                    validate_information_value(field, value)
                except ValueError:
                    result["status"] = "invalid"
                    result["reason"] = "invalid_profile_value"
                else:
                    result["status"] = "available"
                    result["value"] = deepcopy(value)
                    result["source"] = "profile_db"

        validate_information_result(result)
        results.append(result)

    return results