"""Only the server-admitted public-rate path can use ordered, conditional candidates.
All results still pass the existing SearchAgent decision/constraint validators.
"""
from __future__ import annotations
from agent.execution_policy import current_budget
from .selector import live_review


def public_selector(context):
    budget = current_budget()
    spec = context.get("search_spec") or {}
    if (budget is None or budget.route != "public_rate" or context.get("domain") != "product"
            or spec.get("mode") != "recommendations" or len(spec.get("product_types", [])) != 1
            or spec["product_types"][0] not in {"deposit", "savings"}
            or spec.get("review_constraints") or spec.get("review_focus") or context.get("revision_feedback")
            or spec.get("sort") not in ([{"field": "max_rate", "direction": "desc"}], [{"field": "base_rate", "direction": "desc"}])
            or any(f.get("field") != "term_months" or f.get("op") != "eq" or "value_ref" in f for f in spec.get("filters", []))):
        return live_review(context)
    selected = []
    for hit in context.get("hits", []):
        if (hit.get("eligibility", {}).get("status") not in {"eligible", "needs_check"}
                or hit.get("availability") not in {"active", "unknown"} or not hit.get("evidence_refs")):
            continue
        selected.append({"source_id": hit["source_id"], "reason": "확인된 공시 금리 정렬 기준에 해당하는 후보입니다.",
                         "review_checks": [{"condition": "개인 가입 자격 및 우대금리 적용 조건은 별도 확인이 필요합니다.",
                                            "evidence_ref": hit["evidence_refs"][0]}],
                         "constraint_checks": []})
        if len(selected) >= context["candidate_limit"]:
            break
    return {"mode": "recommendations" if selected else "no_match", "selected": selected, "needed_fields": []}
