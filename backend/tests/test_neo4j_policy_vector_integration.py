"""Opt-in live retrieval test for policy semantic search and source evidence."""

import json
import os
from pathlib import Path

import pytest
from neo4j import RoutingControl

from agent.node_agents.search.contracts import SearchRequest
from agent.node_agents.search.neo4j_searcher import Neo4jSearcher
from agent.contracts.search_spec import normalize_spec


QUERY = "청년 월세 지원"


@pytest.mark.skipif(
    os.getenv("RUN_NEO4J_POLICY_VECTOR_INTEGRATION") != "1",
    reason="Set RUN_NEO4J_POLICY_VECTOR_INTEGRATION=1 to use Aura and OpenAI Embeddings.",
)
def test_policy_vector_search_returns_ranked_hits_with_source_evidence():
    spec = normalize_spec("policy", {
        "mode": "recommendations",
        "semantic_query": QUERY,
        "sort": [{"field": "semantic_score", "direction": "desc"}],
    })
    request: SearchRequest = {
        "domain": "policy",
        "objective": QUERY,
        "user_query": "",
        "profile_view": {},
        "as_of": "2026-12-02",
        "limit": 5,
        "search_spec": spec,
        "search_criteria": {},
    }
    searcher = Neo4jSearcher.from_env()
    live_embed = searcher.embed

    def embed_test_phrase(text):
        # The provider receives only the synthetic query, even if the search path changes.
        assert text == QUERY
        return live_embed(text)

    searcher.embed = embed_test_phrase
    with searcher.driver as driver:
        check = searcher.check("policy")
        assert check["embedding_metadata"] == [{"model": "text-embedding-3-small", "dimensions": 1536}]
        assert any(
            index["name"] == "youth_policy_semantic_embedding" and index["state"] == "ONLINE"
            for index in check.get("vector_index", [])
        ), check
        (catalog,) = check["catalog"]
        assert 5 <= catalog["embedded_policies"] <= catalog["policies"]

        result = searcher(request)
        assert result["outcome"] == "found", result["warnings"]
        assert result["facts"] == []
        assert searcher.last_embedding_calls == 1
        hits = result["hits"]
        ids = [hit["source_id"] for hit in hits]
        assert len(ids) == len(set(ids)) == 5
        assert sum("월세" in hit["name"] for hit in hits) >= 3
        scores = [hit["key_attributes"]["semantic_score"] for hit in hits]
        assert scores == sorted(scores, reverse=True)

        records, _, _ = driver.execute_query(
            """
            UNWIND $ids AS id
            MATCH (p:YouthPolicy {policy_id: id})
            OPTIONAL MATCH (p)-[:SUPPORTED_BY]->(e:Evidence)
            WITH p, collect(DISTINCT e{.evidence_id,.source_file,.source_locator,.source_value}) AS direct
            OPTIONAL MATCH (p)-[:HAS_BENEFIT]->(:Benefit)-[:SUPPORTED_BY]->(be:Evidence)
            WITH p, direct, collect(DISTINCT be{.evidence_id,.source_file,.source_locator,.source_value}) AS benefit
            RETURN p.policy_id AS id, direct + benefit AS evidence
            """,
            ids=ids,
            database_=searcher.database,
            routing_=RoutingControl.READ,
        )

    source_file = "data/processed/youth_policy.json"
    source_path = Path(__file__).resolve().parents[2] / source_file
    source_rows = json.loads(source_path.read_text(encoding="utf-8-sig"))["records"]
    graph_evidence = {row["id"]: row["evidence"] for row in records}
    assert set(graph_evidence) == set(ids)
    for hit in hits:
        policy_id = hit["source_id"]
        linked = {
            record["evidence_id"]: record
            for record in graph_evidence[policy_id]
            if record["evidence_id"] in hit["evidence_refs"]
        }
        assert linked, policy_id
        evidence = linked[min(linked)]
        assert evidence["source_file"] == source_file
        records_folder, index, field = evidence["source_locator"].removeprefix("/").split("/")
        assert records_folder == "records"
        source = source_rows[int(index)]
        assert source["policy_id"] == policy_id
        assert source["policy_name"] == hit["name"]
        assert evidence["source_value"] == source[field]
