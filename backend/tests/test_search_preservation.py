import pytest

from agent.supervisor.candidate_budget import validate_candidate_output
from tests.test_e2e_intake_recovery import strict_plan
from tests.test_search_agent_stability import (
    BOOK,
    FakeNeo4j,
    build_financial_product_agent,
    build_policy_agent,
    fixed_agent,
    payload,
    policy,
    product,
    review_all,
)


@pytest.mark.parametrize("types", [["deposit", "savings"], ["savings", "deposit"]])
@pytest.mark.parametrize("limit", [1, 2, 3])
def test_split_plans(types, limit):
    db = FakeNeo4j([product("D", kind="deposit"), product("S"), product("T")])
    agent = fixed_agent(build_financial_product_agent, db)
    agent.planner = lambda *a, **kw: {
        "search_specs": [
            {"mode": "recommendations", "product_types": [t]} for t in types
        ]
    }
    req = payload(
        "product",
        {"mode": "recommendations", "planning": "agent", "product_types": types},
        limit=limit,
    )
    result = agent.invoke(req)
    validate_candidate_output(dict(req, agent="product", depends_on=[]), result)
    data = result["data"]
    assert len(data["search_meta"]["executed_specs"]) == 2
    assert [c["rank"] for c in data["candidates"]] == list(range(1, limit + 1))
    assert {c["product_type"] for c in data["candidates"]} == set(types[:limit])
    assert data["search_meta"]["outcome"] == ("partial" if limit == 1 else "found")
    assert set(result["evidence_refs"]) == {
        r for c in data["candidates"] for r in c["evidence_refs"]
    }


def timeout(context):
    raise TimeoutError


@pytest.mark.parametrize(
    "selector",
    [
        timeout,
        lambda _: {},
        lambda _: {"mode": "no_match", "selected": [], "needed_fields": []},
    ],
)
def test_mixed_keeps_verified_options(selector):
    db = FakeNeo4j([product("A"), product("B")])
    req = payload(
        "product",
        {
            "mode": "mixed",
            "product_types": ["savings"],
            "targets": [{"kind": "product_id", "id": "A"}],
            "fact_fields": ["rate_options"],
        },
    )
    before = fixed_agent(build_financial_product_agent, db, review_all).invoke(req)
    result = fixed_agent(build_financial_product_agent, db, selector).invoke(req)
    assert (
        result["status"] == "completed"
        and result["data"]["search_meta"]["outcome"] == "partial"
    )
    assert result["data"]["facts"] == before["data"]["facts"]
    (fact,) = result["data"]["facts"]
    assert fact["value"][0]["base_rate"]["evidence_ref"] in result["evidence_refs"]
    assert not result["data"]["candidates"]


@pytest.mark.parametrize("district", ["종로구", "서울 종로구", "서울특별시 종로구"])
def test_district_prefix(district):
    db = FakeNeo4j(
        policies=[policy("a", 0.9, "local-a"), policy("b", 0.8, "local-b")], book=BOOK
    )
    req = payload(
        "policy",
        {"mode": "recommendations", "semantic_query": "지원"},
        profile={
            "basic_profile": {"region_sido": "서울", "region_sigungu": district},
            "financial_profile": {},
        },
    )
    result = fixed_agent(build_policy_agent, db).invoke(req)
    assert [c["policy_id"] for c in result["data"]["candidates"]] == ["a"]


def test_nationwide_code_without_residence():
    db = FakeNeo4j(
        policies=[policy("a", 0.9, "all-test"), policy("b", 0.8, "local-b")], book=BOOK
    )
    result = fixed_agent(build_policy_agent, db).invoke(
        payload("policy", {"mode": "recommendations", "semantic_query": "지원"})
    )
    assert [c["policy_id"] for c in result["data"]["candidates"]] == ["a"]


@pytest.mark.parametrize(
    "text",
    [
        "매달 30만원씩 3년 이상 적금 추천해줘",
        "매달 30만원, 기간은 3년 이상 적금 추천해줘",
        "매달 30만원씩 최소 3년 적금 추천해줘",
        "최소 3년 동안 매월 30만원씩 적금 추천해줘",
        "월 30만원 적금 추천해줘. 기간은 최소 3년",
    ],
)
def test_initial_minimum(text):
    result, seen = strict_plan(text, "saving_recommendation")
    assert seen["monthly_contribution_krw"] == 300000
    assert result.update["execution_plan"]["tasks"][0]["search_spec"]["filters"] == [
        {"field": "term_months", "op": "gte", "value": 36}
    ]


def test_first_range_needs_only_term():
    result, seen = strict_plan(
        "매달 30만원씩 1년에서 3년 적금 추천해줘", "saving_recommendation"
    )
    assert seen == {"monthly_contribution_krw": 300000}
    assert [q["fields"] for q in result.update["pending_input"]] == [["term_months"]]


def test_explicit_sort_across_plans_and_missing_type():
    db = FakeNeo4j(
        [
            product("D", kind="deposit", rate=3),
            product("S", rate=5),
            product("T", rate=4),
        ]
    )
    agent = fixed_agent(build_financial_product_agent, db)
    types = ["deposit", "savings"]
    agent.planner = lambda *a, **kw: {
        "search_specs": [
            {"mode": "recommendations", "product_types": [t]} for t in types
        ]
    }
    req = payload(
        "product",
        {
            "mode": "recommendations",
            "planning": "agent",
            "product_types": types,
            "sort": [{"field": "base_rate", "direction": "desc"}],
        },
    )
    result = agent.invoke(req)
    assert [c["product_id"] for c in result["data"]["candidates"]] == ["S", "T", "D"]
    types.pop()
    result = agent.invoke(req)
    assert result["data"]["search_meta"]["outcome"] == "partial"
    assert "PRODUCT_TYPE_COVERAGE_INCOMPLETE" in result["warnings"]


def test_second_plan_failure_keeps_first_and_reports_partial():
    db = FakeNeo4j([product("S")])

    def search(req):
        if req["search_spec"]["product_types"] == ["loan"]:
            raise TimeoutError
        return db(req)

    agent = fixed_agent(build_financial_product_agent, search)
    agent.planner = lambda *a, **kw: {
        "search_specs": [
            {"mode": "recommendations", "product_types": [t]}
            for t in ["loan", "savings"]
        ]
    }
    req = payload("product", {"mode": "recommendations", "planning": "agent"})
    result = agent.invoke(req)
    validate_candidate_output(dict(req, agent="product", depends_on=[]), result)
    assert result["data"]["search_meta"]["outcome"] == "partial"
    assert "RETRIEVER_FAILED" in result["warnings"]
    assert [c["product_id"] for c in result["data"]["candidates"]] == ["S"]


def test_two_facts_plans_keep_both_rate_sources():
    db = FakeNeo4j([product("A"), product("B")])
    agent = fixed_agent(build_financial_product_agent, db)
    agent.planner = lambda *a, **kw: {
        "search_specs": [
            {
                "mode": "facts",
                "targets": [{"kind": "product_id", "id": pid}],
                "fact_fields": ["rate_options"],
            }
            for pid in ["A", "B"]
        ]
    }
    req = payload("product", {"mode": "facts", "planning": "agent"}, limit=0)
    result = agent.invoke(req)
    validate_candidate_output(dict(req, agent="product", depends_on=[]), result)
    assert len(result["data"]["facts"]) == 2
    for fact in result["data"]["facts"]:
        assert fact["value"][0]["base_rate"]["evidence_ref"] in result["evidence_refs"]


def test_unresolved_residence_not_a_catalog_no_match():
    db = FakeNeo4j(policies=[policy("a", 0.9, "local-a")], book=BOOK)
    result = fixed_agent(build_policy_agent, db).invoke(
        payload("policy", {"mode": "recommendations", "semantic_query": "지원"})
    )
    assert result["data"]["search_meta"]["outcome"] == "partial"
    assert not result["data"]["candidates"]


def test_retry_cannot_replace_verified_product_with_unrelated_result():
    db = FakeNeo4j([product("first", term=12), product("second", term=24)])

    def search(req):
        raw = db(req)
        if req["search_spec"]["filters"][0]["value"] == 12:
            raw["outcome"] = "partial"
        return raw

    agent = fixed_agent(build_financial_product_agent, search)

    def planner(*args, feedback=None, **kwargs):
        return {
            "search_specs": [
                {
                    "mode": "recommendations",
                    "product_types": ["savings"],
                    "filters": [
                        {
                            "field": "term_months",
                            "op": "eq",
                            "value": 24 if feedback else 12,
                        }
                    ],
                }
            ]
        }

    agent.planner = planner
    result = agent.invoke(
        payload(
            "product",
            {
                "mode": "recommendations",
                "product_types": ["savings"],
                "planning": "agent",
            },
        )
    )
    assert "SEARCH_SELF_RECOVERY_NO_GAIN" in result["warnings"]
    assert [c["product_id"] for c in result["data"]["candidates"]] == ["first"]
    assert set(result["evidence_refs"]) == set(
        result["data"]["candidates"][0]["evidence_refs"]
    )
