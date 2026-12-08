"""Only the server-admitted public-rate path can use ordered, conditional candidates.
All results still pass the existing SearchAgent decision/constraint validators.
"""
from __future__ import annotations
from agent.graph.execution_policy import current_budget
from .selector import live_review
from .catalog_conditions import public_review_checks


def public_selector(context):
    budget = current_budget()
    spec = context.get("search_spec") or {}
    if (budget is None or budget.route != "public_rate" or context.get("domain") != "product"
            or spec.get("mode") != "recommendations" or len(spec.get("product_types", [])) != 1
            or spec.get("review_constraints") or spec.get("review_focus") or context.get("revision_feedback")):
        return live_review(context)

    kind = spec["product_types"][0]
    sort = spec.get("sort")
    filters = spec.get("filters", [])
    if kind == "loan":
        if (sort != [{"field": "min_rate", "direction": "asc"}]
                or filters != [{"field": "loan_subtype", "op": "eq", "value": "rent_loan"}]):
            return live_review(context)
    elif (kind not in {"deposit", "savings"}
          or sort not in ([{"field": "max_rate", "direction": "desc"}], [{"field": "base_rate", "direction": "desc"}])
          or any(f.get("field") != "term_months" or f.get("op") != "eq" or "value_ref" in f for f in filters)):
        return live_review(context)
    selected = []
    for hit in context.get("hits", []):
        if (hit.get("eligibility", {}).get("status") not in {"eligible", "needs_check"}
                or hit.get("availability") not in {"active", "unknown"} or not hit.get("evidence_refs")):
            continue
        selected.append({"source_id": hit["source_id"], "reason": "확인된 공시 금리 정렬 기준에 해당하는 후보입니다.",
                         "review_checks": public_review_checks(hit, sort[0]["field"]),
                         "constraint_checks": []})
        if len(selected) >= context["candidate_limit"]:
            break
    return {"mode": "recommendations" if selected else "no_match", "selected": selected, "needed_fields": []}
