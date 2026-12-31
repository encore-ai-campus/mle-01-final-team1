"""Regression tests for mixed savings and housing questions with offline fixtures."""
from datetime import date

import pytest

from agent.consultation.context import collect_context
from agent.nodes.output_guard import validate_advice
from agent.node_agents.final_advice_agent import run_final_advice
from agent.node_agents.final_advice_agent.testing.fixtures import (
    ReplayModel, envelope, fund, policy, product, state, task,
)
from agent.node_agents.search.bindings import _prepare_policy, build_search_bindings
from agent.node_agents.search.engine import SearchAgent
from agent.node_agents.search.neo4j_searcher import (
    DIMENSIONS, POLICY_DETAILS, POLICY_NATIONWIDE_VECTOR, POLICY_VECTOR, Neo4jSearcher, policy_hit, product_hit,
)
from agent.nodes.renderer import render_response
from agent.supervisor.supervisor_main import Supervisor
from agent.graph.workflow import build_workflow
from api.consultation_followup_final import prepare_turn
from api.consultation_sessions import ConsultationSessions


QUESTION = (
    "저는 서울 마포구에 사는 26세 1인 가구입니다. 매달 50만 원씩 24개월 동안 "
    "저축하려고 하고, 전월세 집도 알아보고 있어요. 제 조건에 맞는 적금과 "
    "지금 이용할 수 있는 서울 주거 정책을 찾아주세요. 가입·이용 조건과 출처도 알려주세요."
)
AS_OF = "2026-12-04"


@pytest.mark.parametrize(("record", "expected"), [
    ({"application_period_code": "0057002"}, "unknown"),
    ({"application_period_code": "0057002", "business_period_note": "신규 유휴공간 발생 시"}, "unknown"),
    ({"application_period_code": "0057002", "business_period_note": "상시",
      "application_method": "신청기간 : 매 년 1분기 (공고 게시)"}, "unknown"),
    ({"application_period_code": "0057002", "application_method": "모집기간 : 2025. 11. 3. ~ 11. 24."}, "unknown"),
    ({"application_period_code": "0057002", "application_period": "상시접수"}, "active"),
    ({"application_period_code": "0057002", "business_period_note": "상시"}, "active"),
    ({"application_period_code": "0057002", "business_start_date": "2026-12-05"}, "upcoming"),
    ({"application_period_code": "0057002", "business_end_date": "2026-12-03"}, "expired"),
    ({"application_period_code": "0057002", "business_end_date": "invalid"}, "unknown"),
    ({"application_period_code": "0057002", "application_end_date": "2026-12-03"}, "expired"),
    ({"application_period_code": "0057003", "application_method": "추후 모집 예정"}, "unknown"),
    ({"application_period_code": "0057003", "application_start_date": "2026-12-01",
      "application_end_date": "2026-12-31"}, "active"),
    # 신청 종료일이 없으면 지난 사업 종료일로 마감을 판단한다.
    ({"application_period_code": "0057003", "business_start_date": "2025-01-01",
      "business_end_date": "2025-12-31"}, "expired"),
    ({"application_period_code": "0057003", "business_end_date": "2026-12-31"}, "unknown"),
    # 신청 종료일이 있으면 그 날짜가 우선한다.
    ({"application_period_code": "0057001", "application_start_date": "2026-01-01",
      "application_end_date": "2026-12-31", "business_end_date": "2025-12-31"}, "active"),
    ({"application_period_code": "0057003", "business_end_date": "invalid"}, "unknown"),
    # 종료일이 없고 사업 기간이 글로만 지난 연도를 가리키면 마감이다.
    ({"application_period_code": "0057003", "business_period_note": "2025. 1. ~ 12."}, "expired"),
    ({"application_period_code": "0057003", "business_period_note": "2025.1월~12월"}, "expired"),
    ({"application_period_code": "0057002", "business_period_note": "2024년~2025년"}, "expired"),
    # 끝이 열린 기간, 올해·내년 기간, 연도 없는 글은 마감으로 보지 않는다.
    ({"application_period_code": "0057002", "business_period_note": "2019년~계속"}, "unknown"),
    ({"application_period_code": "0057003", "business_period_note": "2023. 7. ~ 현재"}, "unknown"),
    ({"application_period_code": "0057003", "business_period_note": "2024. 11.~"}, "unknown"),
    ({"application_period_code": "0057003", "business_period_note": "2026. 1. ~ 12."}, "unknown"),
    ({"application_period_code": "0057003", "business_period_note": "2025년~2029년"}, "unknown"),
    ({"application_period_code": "0057003", "business_period_note": "학기중"}, "unknown"),
    # 종료일이 있으면 그 날짜가 우선한다.
    ({"application_period_code": "0057001", "application_start_date": "2026-01-01",
      "application_end_date": "2026-12-31", "business_period_note": "2025. 1. ~ 12."}, "active"),
    ({}, "unknown"),
])
def test_policy_application_status_uses_source_code_and_dates(record, expected):
    hit = policy_hit({"id": "housing", "name": "주거 정책", **record}, AS_OF)
    assert hit["availability"] == expected


def test_rolling_policy_reaches_vector_detail_read_with_source_evidence(monkeypatch):
    ref = "youth_policy|housing|business_period_note|processed"
    preview = {"id": "housing", "name": "주거 정책", "score": 0.9,
               "application_period_code": "0057002", "business_end_date": "2026-12-31",
               "business_period_note": "상시"}
    detail = {
        **preview, "evidence": [{"evidence_id": ref, "source_field": "business_period_note"}],
        "regions": [], "institutions": [], "benefits": [], "application_url": "https://example.org/housing",
    }
    searcher = Neo4jSearcher(None, embed=lambda _: [1.0] * DIMENSIONS)
    searcher._embedding_checked = True

    def read(query, **params):
        if query in (POLICY_VECTOR, POLICY_NATIONWIDE_VECTOR):  # 사는 곳 미상이면 전국형 채널을 쓴다(이 정책은 지역 코드 없음)
            return [preview]
        if query == POLICY_DETAILS and params["ids"] == ["housing"]:
            return [detail]
        pytest.fail("Unexpected search query")

    monkeypatch.setattr(searcher, "_run", read)
    searcher_args = {
        "domain": "policy", "as_of": AS_OF, "limit": 1, "profile_view": {},
        "search_spec": {"mode": "recommendations", "semantic_query": "서울 청년 주거",
                        "filters": [{"field": "application_status", "op": "eq", "value": "active"}]},
    }
    result = searcher(searcher_args)
    hit, = result["hits"]
    assert hit["availability"] == "active"
    assert ref in hit["evidence_refs"]


def savings_hit(identifier, limit_note, term=24):
    return product_hit({
        "id": identifier, "name": identifier, "kind": "savings", "institution_id": "bank",
        "additional_note": limit_note,
        "disclosure": {"disclosure_id": identifier + ":d", "disclosure_month": "202612",
                       "disclosure_start_date": "2026-12-01", "disclosure_end_date": "2026-12-31"},
        "options": [{"rate_option_id": identifier + ":rate", "term_months": term,
                     "base_rate": 3.5, "base_rate_basis": "advertised_base_rate"}],
    }, AS_OF)


def test_savings_horizon_cannot_replace_explicit_product_term():
    question = "24개월 동안 저축하려고 합니다. 적금 상품의 만기는 12개월로 추천해 주세요."

    def retrieve(request):
        return {"outcome": "found", "facts": [], "warnings": [], "hits": [
            savings_hit("12-month", "", term=12), savings_hit("24-month", "", term=24),
        ]}

    def select(context):
        return {"mode": "recommendations", "needed_fields": [], "selected": [
            {"source_id": hit["source_id"], "reason": "공시 조건 확인"} for hit in context["hits"]
        ]}

    search = SearchAgent("product", retrieve, select, today=lambda: date.fromisoformat(AS_OF))
    result = search.invoke({
        "task_id": "savings", "run_id": "run", "plan_revision": 1, "scenario_id": None,
        "objective": "12개월 만기 적금 추천", "user_query": question, "profile_view": {}, "candidate_limit": 3,
        "consultation_inputs": collect_context(None, question, "turn", first=True)["facts"],
        "search_spec": {"mode": "recommendations", "product_types": ["savings"],
                        "filters": [{"field": "term_months", "op": "eq", "value": 12}]},
    })
    assert [c["name"] for c in result["data"]["candidates"]] == ["12-month"]


def test_demo_question_passes_all_conditions_and_preserves_independent_candidate():
    requests = {}

    def retrieve(request):
        domain = request["domain"]
        requests[domain] = request
        if domain == "policy":
            return {"outcome": "no_match", "hits": [], "facts": [], "warnings": []}
        return {"outcome": "found", "facts": [], "warnings": [], "hits": [
            savings_hit("insufficient", "월 납입 한도 30만원"),
            savings_hit("application_limit", "- 1인 1계좌\n- 월 가입한도 : 20만원"),
            savings_hit("per_person_limit", "1인당 가입한도 월 30만원"),
            savings_hit("wrong_term", "월 납입 한도 50만원", term=12),
            savings_hit("matching", "월 납입 한도 50만원"),
        ]}

    def select(context):
        return {"mode": "recommendations", "selected": [
            {"source_id": hit["source_id"], "reason": "비교 가능한 적금 후보입니다."}
            for hit in context["hits"]
        ], "needed_fields": []}

    plan = {"kind": "submit_plan", "reason": "독립적인 상품 및 정책 검색",
            "intent": {"purpose": QUESTION, "operation": "new", "supplied_values": {}},
            "execution_plan": {"tasks": [
                {"task_id": "savings", "agent": "product", "objective": "적금 후보",
                 "depends_on": [], "scenario_id": None,
                 "search_spec": {"mode": "recommendations", "product_types": ["savings"],
                                 "filters": [{"field": "term_months", "op": "gte", "value": 12}]}},
                {"task_id": "housing", "agent": "policy", "objective": "서울 주거 정책",
                 "depends_on": [], "scenario_id": None,
                 "search_spec": {"mode": "recommendations", "semantic_query": "서울 청년 주거"}},
            ]}}
    bindings = build_search_bindings(product_searcher=retrieve, policy_searcher=retrieve, product_selector=select)
    graph = build_workflow(supervisor_factory=lambda: Supervisor(decide=lambda _: plan),
                           agents=bindings, complete=True, advice_model=ReplayModel())
    with ConsultationSessions().checkout("demo-fixture") as session:
        request_state, _ = prepare_turn(session, QUESTION)
        result = graph.invoke(request_state)
    assert requests["policy"]["profile_view"]["basic_profile"] == {
        "age": 26, "region_sido": "서울", "region_sigungu": "마포구", "household_size": 1,
    }
    assert {"field": "term_months", "op": "eq", "value": 24} in requests["product"]["search_spec"]["filters"]
    savings = result["agent_results"]["savings"]["data"]["candidates"]
    assert [candidate["name"] for candidate in savings] == ["matching"]
    report = result["workflow_report"]
    assert report["status"] == "partial"
    assert [card["name"] for card in report["response"]["candidate_cards"]] == ["matching"]


@pytest.mark.parametrize("question", [
    "30세 이하 청년 주거 정책을 알려주세요.",
    "제 친구가 30세입니다. 서울 청년 주거정책을 알고 싶어요.",
])
def test_policy_recommendation_does_not_replace_profile_age_with_other_age(question):
    source = {"consultation_context": collect_context(None, question, "turn", first=True),
              "intent": {"supplied_values": {"age": 26}}}
    plan_item = {"search_spec": {"mode": "recommendations", "semantic_query": "청년 주거"}}
    profile = _prepare_policy(source, plan_item)["profile_view"]
    assert profile["basic_profile"]["age"] == 26




@pytest.mark.parametrize(("policy_result", "message"), [
    ("no_match", "조건을 충족하는 청년정책 후보를 찾지 못했습니다."),
    ("partial", "청년정책의 모집 상태나 신청 조건을 추가 확인해야 합니다."),
    ("failed", "청년정책 검색 중 오류가 발생했습니다."),
])
def test_partial_answer_keeps_verified_product_source_and_explains_policy_status(policy_result, message):
    savings, housing = task("savings", "product"), task("housing", "policy")
    if policy_result == "failed":
        housing["status"] = "failed"
    policy_output = envelope(housing, {"mode": "recommendations", "candidates": [], "facts": [],
                                     "search_meta": {"outcome": policy_result}}, [])
    policy_output["status"] = housing["status"]
    f = task("fund", "fund")
    query_state = state(QUESTION, [savings, housing, f], [product(savings, count=1), policy_output, fund(f)])
    drafts = []

    class FundOnlyDraft:
        def invoke(self, context, config=None):
            ref = next(item["ref"] for item in context["references"]
                       if item.get("source_task_id") == "fund" and item["kind"] == "M")
            return {"summary": "일부 항목을 확인했습니다.", "warnings": [],
                    "sections": [{"title": "확인 결과", "body": "[[" + ref + "]]", "refs": [ref]}]}

    composed = run_final_advice(query_state, model=FundOnlyDraft(), draft_sink=drafts.append)
    assert composed["status"] == "partial", composed["diagnostics"]
    query_state["final_advice"] = composed["final_advice"]
    verified, issues = validate_advice(query_state, drafts[0], general=False)
    # Use a rendered, already verified result, even when the prose names no card.
    assert not issues
    query_state["final_advice"] = verified
    response = render_response(query_state)
    card, = response["candidate_cards"]
    assert card["official_url"] == "https://example.invalid/fixture"
    assert card["evidence_refs"]
    assert message in response["answer"]


def test_product_card_survives_when_partial_policy_draft_only_cites_policy():
    savings, housing = task("savings", "product"), task("housing", "policy")
    query_state = state(QUESTION, [savings, housing], [product(savings, count=1), policy(housing)])

    class PolicyOnlyDraft:
        def invoke(self, context, config=None):
            ref = next(item["ref"] for item in context["references"]
                       if item["kind"] == "C" and item.get("agent") == "policy")
            return {"summary": "확인된 정책을 안내합니다.", "warnings": [],
                    "sections": [{"title": "확인 결과", "body": "[[" + ref + "]]", "refs": [ref]}]}

    drafts = []
    composed = run_final_advice(query_state, model=PolicyOnlyDraft(), draft_sink=drafts.append)
    query_state["final_advice"] = composed["final_advice"]
    query_state["final_advice"], issues = validate_advice(query_state, drafts[0], general=False)
    assert not issues
    response = render_response(query_state)
    assert {card["agent"] for card in response["candidate_cards"]} == {"policy", "product"}
