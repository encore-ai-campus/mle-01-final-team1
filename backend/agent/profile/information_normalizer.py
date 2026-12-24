import re
from copy import deepcopy
from datetime import date
from typing import Any

from agent.profile.explicit_profile_facts import parse_household_count

from agent.profile.natural_language_facts import parse_korean_age

from agent.consultation.amounts import MONEY_MAX, parse_money
from agent.profile.extraction_contracts import NormalizedInformation
from agent.profile.extraction_validation import (
    validate_extracted_information,
    validate_extraction_result,
    validate_normalized_information,
)
from agent.profile.information_fields import resolve_information_field
from agent.profile.information_values import validate_information_value
from agent.profile.fallback_extraction_validation import (
    ALLOWED_FALLBACK_FIELDS,
)
from agent.supervisor.contracts import SupervisorContractError


SIDO_ALIASES = {
    "서울": "서울특별시",
    "서울시": "서울특별시",
    "부산": "부산광역시",
    "부산시": "부산광역시",
    "대구": "대구광역시",
    "대구시": "대구광역시",
    "인천": "인천광역시",
    "인천시": "인천광역시",
    "광주": "광주광역시",
    "광주시": "광주광역시",
    "대전": "대전광역시",
    "대전시": "대전광역시",
    "울산": "울산광역시",
    "울산시": "울산광역시",
    "세종": "세종특별자치시",
    "세종시": "세종특별자치시",
    "경기": "경기도",
    "강원": "강원특별자치도",
    "강원도": "강원특별자치도",
    "충북": "충청북도",
    "충남": "충청남도",
    "전북": "전북특별자치도",
    "전라북도": "전북특별자치도",
    "전남": "전라남도",
    "경북": "경상북도",
    "경남": "경상남도",
    "제주": "제주특별자치도",
    "제주도": "제주특별자치도",
}

EMPLOYMENT_ALIASES = {
    "취준생": "job_seeking",
    "구직자": "job_seeking",
    "직장인": "employed",
    "재직중": "employed",
    "자영업자": "self_employed",
    "학생": "student",
    "대학생": "student",
    "대학원생": "student",
    "취업준비생": "job_seeking",
    "취업준비중": "job_seeking",
    "무직": "unemployed",
}

MARITAL_ALIASES = {
    "미혼": "single",
    "기혼": "married",
    "single": "single",
    "married": "married",
}


class AmbiguousValueError(ValueError):
    pass


def normalize_integer(value: Any, suffix: str) -> int:
    if type(value) is int:
        return value

    if isinstance(value, str):
        match = re.fullmatch(
            rf"([0-9]+)\s*(?:{suffix})?",
            value.strip(),
        )
        if match:
            return int(match.group(1))

    if suffix in {"세|살", "살|세"} and isinstance(value, str):
        return parse_korean_age(value)
    raise ValueError("Invalid integer value")


def normalize_birth_date(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Invalid birth date type")

    text = value.strip()

    match = re.fullmatch(
        r"([0-9]{4})\s*년\s*"
        r"([0-9]{1,2})\s*월\s*"
        r"([0-9]{1,2})\s*일",
        text,
    )

    if match:
        year, month, day = map(int, match.groups())
        return date(year, month, day).isoformat()

    if re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}",
        text,
    ):
        return date.fromisoformat(text).isoformat()

    raise ValueError("Invalid birth date format")


def normalize_money(value: Any) -> int:
    if type(value) is int:
        amount = value
    elif isinstance(value, str):
        amount = parse_money(value)
    else:
        raise ValueError("Invalid money type")

    if amount is None or not 0 <= amount <= MONEY_MAX:
        raise ValueError("Invalid money amount")

    return amount


def normalize_value(field: str, raw_value: Any) -> Any:
    field = resolve_information_field(field)["field"]

    if field not in ALLOWED_FALLBACK_FIELDS:
        raise ValueError("Unsupported normalization field")

    value = (
        raw_value.strip()
        if isinstance(raw_value, str)
        else raw_value
    )

    if isinstance(value, str):
        if re.search(r"[~～]|[0-9]\s*(?:살|세|명|인|[억천백십만원\s]+)?\s*(?:이상|이하|초과|미만)", value):
            raise AmbiguousValueError("Uncertain value")

    leaf = field.rsplit(".", 1)[-1]

    if leaf == "age":
        value = normalize_integer(value, "살|세")

    elif leaf == "household_size":
        # Keep the existing integer contract; add exact Korean count spellings.
        try:
            value = normalize_integer(value, "명|인")
        except ValueError:
            value = parse_household_count(value)

    elif leaf == "birth_date":
        value = normalize_birth_date(value)

    elif leaf.endswith("_krw"):
        value = normalize_money(value)

    elif leaf in {"owns_home", "has_regular_income"}:
        if type(value) is not bool:
            raise ValueError("Boolean required")

    elif leaf == "region_sido":
        if not isinstance(value, str):
            raise ValueError("Invalid region type")

        # Gwangju may refer to different administrative areas.
        if value in {"광주", "광주시"}:
            raise AmbiguousValueError("Ambiguous region")

        value = SIDO_ALIASES.get(value, value)

        if value not in SIDO_ALIASES.values():
            raise ValueError("Unknown region")

    elif leaf == "region_sigungu":
        if not isinstance(value, str) or not value:
            raise ValueError("Invalid district")

    elif leaf == "employment_status":
        if not isinstance(value, str):
            raise ValueError("Invalid employment type")

        compact = re.sub(r"\s+", "", value)
        value = EMPLOYMENT_ALIASES.get(compact, value)

    elif leaf == "marital_status":
        if not isinstance(value, str):
            raise ValueError("Invalid marital status type")

        if value not in MARITAL_ALIASES:
            raise ValueError("Unsupported marital status")

        value = MARITAL_ALIASES[value]

    validate_information_value(field, value)

    return value


def normalize_information(
    information,
    *,
    user_text: str,
    turn_id: str,
) -> NormalizedInformation:
    validate_extracted_information(
        information,
        user_text=user_text,
        turn_id=turn_id,
    )

    result = deepcopy(information)
    raw_value = result.pop("raw_value")

    result["field"] = resolve_information_field(
        result["field"]
    )["field"]

    try:
        result["value"] = normalize_value(
            result["field"],
            raw_value,
        )
        result["status"] = "extracted"

    except AmbiguousValueError:
        result["status"] = "ambiguous"
        result["reason"] = "ambiguous_value"

    except (ValueError, SupervisorContractError):
        result["status"] = "invalid"
        result["reason"] = "invalid_value"

    validate_normalized_information(
        result,
        user_text=user_text,
        turn_id=turn_id,
    )

    return result


def normalize_extracted_information(
    extraction_result,
    *,
    user_text: str,
    turn_id: str,
) -> list[NormalizedInformation]:
    validate_extraction_result(
        extraction_result,
        user_text=user_text,
        turn_id=turn_id,
    )

    return [
        normalize_information(
            item,
            user_text=user_text,
            turn_id=turn_id,
        )
        for item in extraction_result["information"]
    ]


