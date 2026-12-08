"""Live regression for savings recommendation ranking and source evidence."""

import json
import os
from pathlib import Path

import pytest
from neo4j import RoutingControl

from agent.node_agents.search.contracts import SearchRequest
from agent.node_agents.search.neo4j_searcher import Neo4jSearcher
from agent.contracts.search_spec import normalize_spec


@pytest.mark.skipif(
    os.getenv("RUN_NEO4J_INTEGRATION") != "1",
    reason="Set RUN_NEO4J_INTEGRATION=1 to run against the configured Neo4j catalog.",
)
def test_savings_recommendations_match_ranked_source_and_evidence():
    as_of = "2026-10-31"
    month = "202610"
    root = Path(__file__).resolve().parents[2]
    source_file = "data/processed/savings_rates.json"
    rates = json.loads((root / source_file).read_text(encoding="utf-8-sig"))["records"]
    products_path = root / "data/processed/savings_products.json"
    products = json.loads(products_path.read_text(encoding="utf-8-sig"))["records"]
    products_by_id = {p["product_id"]: p for p in products if p["disclosure_month"] == month}

    source_options = []
    for index, rate in enumerate(rates):
        base = rate["base_rate"]
        if (rate["disclosure_month"] != month or rate["term_months"] != 12
                or type(base) not in (int, float)
                or rate["rate_basis"].get("base_rate") != "advertised_base_rate"):
            continue
        product_id = rate["product_id"]
        product = products_by_id[product_id]
        starts, ends = product["disclosure_start_date"], product["disclosure_end_date"]
        if (starts and starts > as_of) or (ends and ends < as_of):
            continue
        option_id = f"{product_id}:{month}:{rate['rate_type_code']}:12:{rate['saving_type_code']}"
        source_options.append((-base, product_id, option_id, index))

    ranked_products = {}
    for option in sorted(source_options):
        ranked_products.setdefault(option[1], option)
    expected = list(ranked_products.values())[:5]
    assert len(expected) == 5

    term = {"field": "term_months", "op": "eq", "value": 12}
    spec = normalize_spec("product", {
        "mode": "recommendations",
        "product_types": ["savings"],
        "filters": [term],
        "sort": [{"field": "base_rate", "direction": "desc"}],
    })
    request: SearchRequest = {
        "domain": "product", "objective": "12개월 적금의 공시 기본금리순",
        "user_query": "", "profile_view": {}, "as_of": as_of, "limit": 5,
        "search_spec": spec, "search_criteria": {},
    }
    searcher = Neo4jSearcher.from_env()
    with searcher.driver as driver:
        result = searcher(request)
        assert result["outcome"] == "found", result["warnings"]
        assert not result["facts"]
        assert searcher.last_embedding_calls == 0
        hits = result["hits"]
        assert [hit["source_id"] for hit in hits] == [option[1] for option in expected]

        expected_evidence = {}
        for hit, (negative_base, product_id, option_id, index) in zip(hits, expected, strict=True):
            (option,) = hit["key_attributes"]["rate_options"]
            assert option["rate_option_id"] == option_id
            assert option["term_months"]["value"] == 12
            assert option["base_rate_basis"] == "advertised_base_rate"
            rate = option["base_rate"]
            assert rate["unit"] == "%/year"
            assert rate["value"] == pytest.approx(-negative_base)
            assert rate["evidence_ref"] in hit["evidence_refs"]
            product = products_by_id[product_id]
            dates_known = product["disclosure_start_date"] and product["disclosure_end_date"]
            assert hit["availability"] == ("active" if dates_known else "unknown")
            expected_evidence[option_id] = (
                rate["evidence_ref"], f"/records/{index}/base_rate", -negative_base,
            )

        records, _, _ = driver.execute_query(
            """
            MATCH (r:RateOption)-[:SUPPORTED_BY]->(e:Evidence {supports_property: 'base_rate'})
            WHERE r.rate_option_id IN $ids
            RETURN r.rate_option_id AS option_id, e.evidence_id AS ref, e.source_file AS file,
                   e.source_locator AS locator, e.source_value AS value
            """,
            ids=list(expected_evidence),
            database_=searcher.database,
            routing_=RoutingControl.READ,
        )
        assert sorted(record["option_id"] for record in records) == sorted(expected_evidence)
        for record in records:
            ref, locator, value = expected_evidence[record["option_id"]]
            assert record["file"] == source_file
            assert record["ref"] == ref
            assert record["locator"] == locator
            assert record["value"] == pytest.approx(value)

        no_match = normalize_spec("product", {
            **spec, "filters": [term, {"field": "base_rate", "op": "gte", "value": 100}],
        })
        empty = searcher({**request, "search_spec": no_match})
        assert empty["outcome"] == "no_match", empty["warnings"]
        assert empty["hits"] == []
        assert searcher.last_embedding_calls == 0
