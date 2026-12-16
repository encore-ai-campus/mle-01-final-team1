from datetime import date
from typing import Any, Literal, TypedDict

from agent.profile.derived_information import calculate_age
from agent.profile.information_values import (
    validate_information_value,
)
from agent.node_agents.search.retrieval_stability import (
    _SIDO,
    parent_city,
    region_sido,
)


ConsistencyStatus = Literal[
    "consistent",
    "inconsistent",
    "unverified",
]


class ConsistencyIssue(TypedDict):
    fields: list[str]
    status: ConsistencyStatus
    reason: str


BIRTH_DATE = "basic_profile.birth_date"
AGE = "basic_profile.age"
SIDO = "basic_profile.region_sido"
SIGUNGU = "basic_profile.region_sigungu"

TOTAL_ASSETS = "financial_profile.total_assets_krw"
AVAILABLE_ASSETS = "financial_profile.available_assets_krw"

TOTAL_DEBT = "financial_profile.total_debt_krw"
MONTHLY_DEBT_PAYMENT = (
    "financial_profile.monthly_debt_payment_krw"
)


CHECKED_FIELDS = (
    BIRTH_DATE,
    AGE,
    SIDO,
    SIGUNGU,
    TOTAL_ASSETS,
    AVAILABLE_ASSETS,
    TOTAL_DEBT,
    MONTHLY_DEBT_PAYMENT,
)


def check_region_consistency(
    sido: str,
    sigungu: str,
    codebook: dict[str, Any] | None,
) -> ConsistencyStatus:
    """Check a region pair against known administrative labels."""

    if not isinstance(sido, str) or not sido.strip():
        return "unverified"

    if not isinstance(sigungu, str) or not sigungu.strip():
        return "unverified"

    if not isinstance(codebook, dict):
        return "unverified"

    regions = codebook.get("regions")

    if not isinstance(regions, dict) or not regions:
        return "unverified"

    sido = _SIDO.get(sido.strip(), sido.strip())
    sigungu = sigungu.strip()

    matching_regions = []
    known_provinces = set()

    for entry in regions.values():
        if not isinstance(entry, dict):
            return "unverified"

        province = entry.get("sido")
        district = entry.get("sigungu")

        if not isinstance(province, str) or not province.strip():
            return "unverified"

        if district is not None and (
            not isinstance(district, str)
            or not district.strip()
        ):
            return "unverified"

        province = _SIDO.get(province, province)

        known_provinces.add(
            region_sido(province, district, sido)
        )

        if not district:
            continue

        if (
            district == sigungu
            or parent_city(district) == sigungu
        ):
            matching_regions.append(
                region_sido(province, district, sido)
            )

    if sido in matching_regions:
        return "consistent"

    if sido not in known_provinces:
        return "unverified"

    if matching_regions:
        return "inconsistent"

    return "unverified"


def validate_cross_fields(
    values: dict[str, Any],
    *,
    as_of: date,
    codebook: dict[str, Any] | None = None,
) -> list[ConsistencyIssue]:
    """Validate relationships between available profile values."""

    if not isinstance(values, dict):
        raise TypeError("Profile values must be a dictionary")

    if type(as_of) is not date:
        raise ValueError("Invalid reference date")

    issues: list[ConsistencyIssue] = []
    valid_values = {}

    def add_issue(fields, status, reason):
        issues.append({
            "fields": fields,
            "status": status,
            "reason": reason,
        })

    # Validate individual values before comparing them.
    for field in CHECKED_FIELDS:
        value = values.get(field)

        if value is None:
            continue

        try:
            validate_information_value(field, value)
        except (ValueError, TypeError, KeyError):
            add_issue(
                [field],
                "inconsistent",
                "invalid_field_value",
            )
        else:
            valid_values[field] = value

    # Birth date and age.
    if BIRTH_DATE in valid_values:
        try:
            calculated_age = calculate_age(
                valid_values[BIRTH_DATE],
                as_of,
            )
        except (ValueError, TypeError):
            add_issue(
                [BIRTH_DATE],
                "inconsistent",
                "invalid_birth_date",
            )
        else:
            if AGE in valid_values:
                if calculated_age != valid_values[AGE]:
                    add_issue(
                        [BIRTH_DATE, AGE],
                        "inconsistent",
                        "birth_date_age_mismatch",
                    )

    # Administrative region.
    if SIDO in valid_values and SIGUNGU in valid_values:
        status = check_region_consistency(
            valid_values[SIDO],
            valid_values[SIGUNGU],
            codebook,
        )

        if status != "consistent":
            add_issue(
                [SIDO, SIGUNGU],
                status,
                (
                    "region_mismatch"
                    if status == "inconsistent"
                    else "region_not_verified"
                ),
            )

    # Available assets must not exceed total assets.
    if (
        TOTAL_ASSETS in valid_values
        and AVAILABLE_ASSETS in valid_values
    ):
        if (
            valid_values[AVAILABLE_ASSETS]
            > valid_values[TOTAL_ASSETS]
        ):
            add_issue(
                [TOTAL_ASSETS, AVAILABLE_ASSETS],
                "inconsistent",
                "available_assets_exceed_total_assets",
            )

    # Outstanding payments with no reported debt.
    if (
        TOTAL_DEBT in valid_values
        and MONTHLY_DEBT_PAYMENT in valid_values
    ):
        if (
            valid_values[TOTAL_DEBT] == 0
            and valid_values[MONTHLY_DEBT_PAYMENT] > 0
        ):
            add_issue(
                [TOTAL_DEBT, MONTHLY_DEBT_PAYMENT],
                "inconsistent",
                "debt_payment_without_total_debt",
            )

    return issues
