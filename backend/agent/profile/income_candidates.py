import re
from typing import Any

from agent.consultation.amounts import MONEY, parse_money


INCOME_PATTERN = re.compile(
    rf"(?:(?P<basis_before>세전|세후)\s*)?"
    rf"(?P<label>월\s*실수령액|월급|월\s*소득|연봉|연소득)"
    rf"\s*(?:은|는|이|을|도|:)?\s*"
    rf"(?:(?P<basis_after>세전|세후)\s*)?"
    rf"(?P<amount>{MONEY})"
)


def extract_income_candidates(
    text: str,
) -> list[dict[str, Any]]:
    """소득 정보를 추출하되 불명확한 후보도 보존한다."""

    candidates = []

    for match in INCOME_PATTERN.finditer(text):
        label = re.sub(r"\s+", "", match["label"])

        basis_before = match["basis_before"]
        basis_after = match["basis_after"]

        raw_amount = match["amount"]
        amount = parse_money(raw_amount)

        period = (
            "annual" if label in {"연봉", "연소득"}
            else "monthly"
        )

        explicit_bases = {
            basis
            for basis in (basis_before, basis_after)
            if basis is not None
        }

        if label == "월실수령액":
            explicit_bases.add("세후")

        target_field = None
        reason = None

        if len(explicit_bases) > 1:
            tax_basis = "unknown"
            reason = "conflicting_tax_basis"

        elif explicit_bases == {"세후"}:
            tax_basis = "net"

        elif explicit_bases == {"세전"}:
            tax_basis = "gross"

        else:
            tax_basis = "unknown"
            reason = "unknown_tax_basis"

        if amount is None:
            reason = "invalid_income_amount"

        elif reason is None:
            if period == "monthly" and tax_basis == "net":
                target_field = (
                    "financial_profile.monthly_net_income_krw"
                )

            elif period == "annual" and tax_basis == "gross":
                target_field = (
                    "financial_profile.annual_gross_income_krw"
                )

            else:
                reason = "unsupported_income_type"

        candidates.append({
            "type": "income",
            "period": period,
            "raw_amount": raw_amount,
            "amount_krw": amount,
            "tax_basis": tax_basis,
            "target_field": target_field,
            "raw_text": match.group(0),
            "status": (
                "resolved" if target_field is not None
                else "unresolved"
            ),
            "reason": reason,
        })

    return candidates
