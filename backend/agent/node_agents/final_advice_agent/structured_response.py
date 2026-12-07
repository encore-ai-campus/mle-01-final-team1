"""Normal public-rate composition; not a recovery response or an eligibility decision.
Uses the same verified token resolver, builder and downstream Output Guard as the LLM.
"""
from __future__ import annotations
from .agent import resolve_for_advice
from .tools.response_builder import build_advice
from agent.supervisor.adaptive_decision import public_rate_query
from agent.node_agents.search.catalog_conditions import public_condition_summary, rate_caveat


def public_rate_draft(resolved, query):
    sections = []
    for key, item in resolved.items.items():
        if item.get("kind") != "C" or item.get("internal", {}).get("agent") != "product":
            continue
        candidate = item["internal"]["candidate"]
        if candidate.get("product_type") != query.product_type:
            return None
        metrics = {v["payload"]["name"]: k for k, v in resolved.items.items()
                   if v.get("kind") == "M" and v.get("internal", {}).get("candidate_key") == key}
        # Missing/unverified sort metric must not silently become a rank.
        if query.sort_field not in metrics:
            return None
        keys = [key]
        lines = [public_condition_summary(candidate)]
        for field in dict.fromkeys([query.sort_field, "base_rate", "max_rate", "term_months"]):
            if field in metrics:
                keys.append(metrics[field])
                lines.append("- [[" + metrics[field] + "]]")
        sections.append({"title": "[[" + key + "]]", "body": "\n".join(lines), "refs": keys})
    if len(sections) > query.count:
        return None
    warnings = []
    if query.product_type == "loan":
        warnings.append("공시 검색 범위는 전세자금대출입니다. 실제 적용금리는 개인별 심사와 우대조건에 따라 달라질 수 있습니다.")
    elif any(rate_caveat(v.get('internal',{}).get('candidate',{})) for v in resolved.items.values() if v.get('kind') == 'C'):
        warnings.append("최고금리는 공시 금리이며 개인 적용금리와 다를 수 있습니다.")
    if len(sections) < query.count:
        warnings.append("요청 수만큼의 검증된 후보를 확보하지 못했습니다.")
    if not sections:
        if resolved.items or not resolved.outcomes:
            return None
        sections = [{"title": "검색 결과 안내", "body": "현재 검색 범위에서 해당 조건의 검증된 후보를 확보하지 못했습니다. 전체 상품이 없다는 의미는 아닙니다.", "refs": []}]
    return {"summary": "요청하신 공시 금리 기준의 금융상품 조회 결과입니다.", "sections": sections, "warnings": warnings}


def run_public_rate_advice(state, *, draft_sink=None):
    """Return None on unsupported/missing references so the normal composer can handle it."""
    try:
        plan = state.get("execution_plan") or {}
        tasks = plan.get("tasks") or []
        if len(tasks) != 1 or tasks[0].get("agent") != "product" or tasks[0].get("scenario_id") is not None:
            return None
        resolved, comparison = resolve_for_advice(state, general=False)
        query = public_rate_query(resolved.question)
        if query is None or not resolved.accepted or comparison and comparison.get("kind") == "scenario":
            return None
        draft = public_rate_draft(resolved, query)
        if draft is None:
            return None
        advice = build_advice(resolved, draft, comparison)
        partial = bool(resolved.blocked or resolved.omissions or any(o.get("outcome") == "partial" for o in resolved.outcomes)
                       or sum(v.get("kind") == "C" for v in resolved.items.values()) < query.count)
        if draft_sink is not None:
            draft_sink(draft)
        return {"status": "partial" if partial else "draft_ready", "final_advice": advice,
                "diagnostics": {"code": None, "model_calls": 0, "accepted_task_ids": list(resolved.accepted),
                                "blocked_tasks": dict(resolved.blocked), "omissions": list(resolved.omissions),
                                "reference_count": len(resolved.items), "comparison_status": comparison["status"] if comparison else "not_requested",
                                "composition_mode": "public_rate_template"}}
    except Exception:
        # No guard bypass; the existing verified composer/fallback path handles unsupported data.
        return None
