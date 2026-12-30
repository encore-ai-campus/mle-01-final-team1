"""검색이 요청된 금리 기준으로 정렬한 경우에만 화면 카드에 순위와 기준이 실린다."""

from agent.node_agents.final_advice_agent.agent import run_final_advice
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel, case
from agent.node_agents.final_advice_agent.tools.result_resolver import rank_basis
from agent.nodes.output_guard import validate_advice
from agent.nodes.renderer import render_response
from agent.nodes.review_common import run_acceptance

MAX_DESC = {"field": "max_rate", "direction": "desc"}


def _cards(sort=None, *, ranks=(1, 2), specs=None):
    s = case("candidate")
    data = s["agent_results"]["product"]["data"]
    if specs is not None:
        data["search_meta"].update(executed_specs=specs, executed_spec=specs[0])
    elif sort is not None:
        data["search_meta"]["executed_spec"] = {"mode": "recommendations", "product_types": ["savings"], "sort": sort}
    for candidate, rank in zip(data["candidates"], ranks):
        candidate["rank"] = rank
    s["review_results"] = {}
    s["review_results"], _ = run_acceptance(s, replay=lambda _: [])
    drafts = []
    result = run_final_advice(s, model=ReplayModel(), draft_sink=drafts.append)
    s["final_advice"] = result["final_advice"]
    s["final_advice"], issues = validate_advice(s, drafts[0])
    assert issues == []
    return render_response(s)["candidate_cards"]


def test_requested_rate_sort_puts_rank_and_basis_on_cards():
    cards = _cards([MAX_DESC])
    assert [(c["rank"], c["rank_basis"]) for c in cards] == [(1, MAX_DESC), (2, MAX_DESC)]


def test_default_order_has_no_rank_basis():
    assert all("rank_basis" not in c and "rank" not in c for c in _cards())


def test_combined_plans_with_different_sorts_have_no_rank_basis():
    specs = [{"sort": [MAX_DESC]}, {"sort": [{"field": "base_rate", "direction": "desc"}]}]
    assert all("rank_basis" not in c for c in _cards(specs=specs))


def test_rank_basis_rules():
    meta = lambda sort: {"search_meta": {"executed_spec": {"sort": sort}}}
    assert rank_basis(meta([MAX_DESC]), "product") == MAX_DESC
    assert rank_basis(meta([MAX_DESC]), "policy") is None
    assert rank_basis(meta([{"field": "term_months", "direction": "desc"}]), "product") is None
    assert rank_basis({"search_meta": {}}, "product") is None


def _advice(sort=None):
    s = case("candidate")
    data = s["agent_results"]["product"]["data"]
    if sort is not None:
        data["search_meta"]["executed_spec"] = {"mode": "recommendations", "product_types": ["savings"], "sort": sort}
    for candidate, rank in zip(data["candidates"], (1, 2)):
        candidate["rank"] = rank
    s["review_results"] = {}
    s["review_results"], _ = run_acceptance(s, replay=lambda _: [])
    model = ReplayModel()
    result = run_final_advice(s, model=model, draft_sink=lambda _: None)
    candidates = [r for r in model.context["references"] if r["kind"] == "C"]
    body = next((sec["body"] for sec in result["final_advice"]["sections"] if sec["title"] == "비교 기준 및 결과"), "")
    return candidates, body


def test_final_advice_model_sees_server_rank_and_comparison_states_the_order():
    candidates, body = _advice([MAX_DESC])
    assert [(c.get("rank"), c.get("rank_basis")) for c in candidates] == [(1, MAX_DESC), (2, MAX_DESC)]
    assert "우대조건을 모두 채웠을 때의 최고금리가 높은 순" in body
    assert "확인되지 않은 순위" not in body


def test_final_advice_without_requested_sort_keeps_no_rank():
    candidates, body = _advice()
    assert all("rank" not in c and "rank_basis" not in c for c in candidates)
    assert "높은 순" not in body
