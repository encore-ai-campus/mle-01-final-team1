"""금융 프로필을 숫자 조건·검토 문맥으로 변환한다. LLM/DB 호출 없음."""
from __future__ import annotations
import re


def product_types(objective: str) -> list[str]:
    """작업 목적의 명시 유형만 추출. 모호/복합 목적에는 강제 단일 분류 금지."""
    text = objective.lower()
    terms = {"deposit": ("예금", "deposit"), "savings": ("적금", "적립식", "savings"),
             "loan": ("대출", "대환", "loan", "mortgage")}
    return [kind for kind, words in terms.items() if any(w in text for w in words)]


def _money(value):
    return value if type(value) is int and value >= 0 else None


def build_search_conditions(objective, profile, as_of, *, spec):
    financial = profile.get("financial_profile", {})
    kinds = spec.get("product_types", [])
    term = next((f["value"] for f in spec.get("filters", []) if f["field"]=="term_months" and f["op"]=="eq"), None)
    net, living, debt = (_money(financial.get(k)) for k in (
        "monthly_net_income_krw", "monthly_living_expenses_krw", "monthly_debt_payment_krw"))
    # 잉여 추정치는 가입/상환 가능 확정액이 아니다. 지출 중복 여부는 확인 필요.
    cashflow = None if None in (net, living, debt) else net - living - debt
    return {
        "strategy": "structured_conditions", "as_of": as_of,
        "product_types": kinds,
        "filters": spec.get("filters", []), "sort": spec.get("sort", []),
        "explicit_term_months": term,
        "available_assets_krw": _money(financial.get("available_assets_krw")),
        "monthly_surplus_estimate_krw": cashflow,
        "monthly_surplus_basis": "net_income_minus_living_expenses_minus_debt_payment" if cashflow is not None else None,
        "sort_by_type": {"deposit": ["base_rate_desc", "max_rate_desc"],
                         "savings": ["base_rate_desc", "max_rate_desc"],
                         "loan": ["comparable_disclosed_rate_asc"]},
        "group_by": "product_id",
        "unknown_values": "retain_for_review",
        "query_scope": spec["mode"],
    }
