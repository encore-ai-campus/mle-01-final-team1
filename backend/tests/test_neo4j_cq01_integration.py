"""Live CQ-01 regression test against the team Neo4j catalog snapshot."""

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
def test_cq01_won_plus_deposit_base_rate_and_source():
    product_id = "fss:deposit:0010001:WR0001B"
    request: SearchRequest = {
        "domain": "product",
        "objective": "WON플러스예금 12개월 단리 기본금리 조회",
        "user_query": "WON플러스예금의 12개월 기본금리는?",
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
        assert len(options) == 1, options
        (option,) = options
        assert option["disclosure_id"] == f"{product_id}:202610"
        assert option["rate_option_id"] == f"{product_id}:202610:S:12"
        rate = option["base_rate"]
        assert rate["value"] == pytest.approx(3.60)
        assert rate["unit"] == "%/year"

        evidence_records, _, _ = driver.execute_query(
            """
            MATCH (:RateOption {rate_option_id: $rate_option_id})
                  -[:SUPPORTED_BY]->(e:Evidence {
                      evidence_id: $evidence_ref, supports_property: 'base_rate'
                  })
            RETURN e.source_file AS source_file, e.source_field AS source_field,
                   e.source_locator AS source_locator, e.source_value AS source_value
            """,
            rate_option_id=option["rate_option_id"],
            evidence_ref=rate["evidence_ref"],
            database_=searcher.database,
            routing_=RoutingControl.READ,
        )

    assert len(evidence_records) == 1, evidence_records
    (evidence,) = evidence_records
    assert evidence["source_file"] == "data/processed/deposit_rates.json"
    assert evidence["source_field"] == "base_rate"
    assert evidence["source_locator"] == "/records/3/base_rate"

    source_file = Path(__file__).resolve().parents[2] / evidence["source_file"]
    source_rate = json.loads(source_file.read_text(encoding="utf-8-sig"))["records"][3]["base_rate"]
    assert evidence["source_value"] == pytest.approx(3.60)
    assert rate["value"] == pytest.approx(source_rate)
