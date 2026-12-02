"""Live CQ-02 regression test for savings rates and their Neo4j evidence."""

import json
import os
from pathlib import Path

import pytest
from neo4j import RoutingControl

from agent.node_agents.search.contracts import SearchRequest
from agent.node_agents.search.neo4j_searcher import Neo4jSearcher


@pytest.mark.skipif(
    os.getenv("RUN_NEO4J_INTEGRATION") != "1",
    reason="Set RUN_NEO4J_INTEGRATION=1 to run against the configured Neo4j catalog.",
)
def test_cq02_woori_super_savings_rates_and_sources_by_saving_type():
    product_id = "fss:saving:0010001:WR0001F"
    request: SearchRequest = {
        "domain": "product",
        "objective": "우리SUPER주거래적금 12개월 단리 기본·최고금리 조회",
        "user_query": "우리SUPER주거래적금 12개월 기본금리와 최고금리는?",
        "profile_view": {},
        "as_of": "2026-10-31",
        "limit": 10,
        "search_spec": {
            "mode": "facts",
            "targets": [{"kind": "product_id", "id": product_id}],
            "fact_fields": ["rate_options"],
        },
        "search_criteria": {},
        "fact_limit": {"max_records": 30},
    }
    source_file = "data/processed/savings_rates.json"
    source_path = Path(__file__).resolve().parents[2] / source_file
    source_rows = json.loads(source_path.read_text(encoding="utf-8-sig"))["records"]
    source_indices = {"S": 0, "F": 3}
    expected_rates = {"base_rate": 2.45, "max_rate": 3.85}
    disclosure_id = f"{product_id}:202610"

    searcher = Neo4jSearcher.from_env()
    with searcher.driver as driver:
        result = searcher(request)
        assert result["outcome"] == "found", result["warnings"]
        (fact,) = result["facts"]
        assert fact["entity_ref"] == {"kind": "product_id", "id": product_id}
        assert fact["field"] == "rate_options"
        assert fact["status"] == "verified"

        options = [
            option
            for option in fact["value"]
            if option.get("term_months", {}).get("value") == 12
            and option.get("rate_type_code") == "S"
        ]
        assert sorted(option["saving_type_code"] for option in options) == ["F", "S"]

        lookups = []
        for option in options:
            saving_type = option["saving_type_code"]
            rate_option_id = f"{disclosure_id}:S:12:{saving_type}"
            assert option["disclosure_id"] == disclosure_id
            assert option["rate_option_id"] == rate_option_id

            for field, expected_value in expected_rates.items():
                rate = option[field]
                source_index = source_indices[saving_type]
                assert rate["value"] == pytest.approx(expected_value)
                assert rate["unit"] == "%/year"
                source = source_rows[source_index]
                assert source["product_id"] == product_id
                assert source["disclosure_month"] == "202610"
                assert source["saving_type_code"] == saving_type
                assert source["rate_type_code"] == "S"
                assert source["term_months"] == 12
                assert rate["value"] == pytest.approx(source[field])
                lookups.append({
                    "rate_option_id": rate_option_id,
                    "evidence_ref": rate["evidence_ref"],
                    "field": field,
                    "expected_locator": f"/records/{source_index}/{field}",
                    "expected_value": source[field],
                })

        evidence_records, _, _ = driver.execute_query(
            """
            UNWIND $lookups AS lookup
            MATCH (:RateOption {rate_option_id: lookup.rate_option_id})
                  -[:SUPPORTED_BY]->(e:Evidence {
                      evidence_id: lookup.evidence_ref, supports_property: lookup.field
                  })
            RETURN lookup, e.source_file AS source_file, e.source_field AS source_field,
                   e.source_locator AS source_locator, e.source_value AS source_value
            """,
            lookups=lookups,
            database_=searcher.database,
            routing_=RoutingControl.READ,
        )

    assert sorted(row["lookup"]["expected_locator"] for row in evidence_records) == sorted(
        lookup["expected_locator"] for lookup in lookups
    )
    for evidence in evidence_records:
        lookup = evidence["lookup"]
        assert evidence["source_file"] == source_file
        assert evidence["source_field"] == lookup["field"]
        assert evidence["source_locator"] == lookup["expected_locator"]
        assert evidence["source_value"] == pytest.approx(lookup["expected_value"])
