"""Live CQ-04 regression for a policy application deadline and its sources."""

import json
import os
from copy import deepcopy
from pathlib import Path

import pytest
from neo4j import RoutingControl

from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.policy_agent.policy_agent_main import build_policy_binding
from agent.node_agents.search.neo4j_searcher import Neo4jSearcher
from agent.supervisor import Supervisor
from agent.supervisor.runtime import make_input
from agent.graph.workflow import build_workflow


@pytest.mark.skipif(
    os.getenv("RUN_NEO4J_INTEGRATION") != "1",
    reason="Set RUN_NEO4J_INTEGRATION=1 to run against the configured Neo4j catalog.",
)
def test_cq04_youth_policy_application_period_and_deadline():
    policy_id = "20261006005400213910"
    fields = ["application_period", "application_method"]
    question = "청년 우울증 치료비 지원 추가 모집의 접수기간과 마감 시각을 알려줘"
    decision = {
        "kind": "submit_plan",
        "reason": "정책 공고의 접수기간과 원문 확인",
        "intent": {
            "purpose": question,
            "operation": "new",
            "supplied_values": {},
            "profile_update_status": "not_needed",
        },
        "execution_plan": {"tasks": [{
            "task_id": "deadline",
            "agent": "policy",
            "objective": question,
            "depends_on": [],
            "scenario_id": None,
            "search_spec": {
                "mode": "facts",
                "targets": [{"kind": "policy_id", "id": policy_id}],
                "fact_fields": fields,
            },
        }]},
    }

    source_file = "data/processed/youth_policy.json"
    source_path = Path(__file__).resolve().parents[2] / source_file
    source_index = 816
    source = json.loads(source_path.read_text(encoding="utf-8-sig"))["records"][source_index]
    assert source["policy_id"] == policy_id
    assert (source["application_start_date"], source["application_end_date"]) == ("2026-10-06", "2026-10-23")
    assert source["application_period"] == "20261006 ~ 20261023"
    deadline = "2026. 10. 23.(금) 18:00"
    assert deadline in source["application_method"]

    searcher = Neo4jSearcher.from_env()
    with searcher.driver as driver:
        graph = build_workflow(
            supervisor_factory=lambda: Supervisor(decide=lambda _: deepcopy(decision)),
            agents={"policy": build_policy_binding(searcher)},
            complete=True,
            reflection_semantic=False,
            advice_model=ReplayModel(),
        )
        state = graph.invoke(make_input(None, question), config={"recursion_limit": 128})
        result = state["agent_results"]["deadline"]
        assert result["status"] == "completed", result["warnings"]
        assert result["data"]["search_meta"]["outcome"] == "found"
        facts = result["data"]["facts"]
        assert sorted(fact["field"] for fact in facts) == sorted(fields)
        facts_by_field = {fact["field"]: fact for fact in facts}
        for field, fact in facts_by_field.items():
            assert fact["entity_ref"] == {"kind": "policy_id", "id": policy_id}
            assert fact["status"] == "verified"
            assert fact["value"] == source[field]

        records, _, _ = driver.execute_query(
            """
            MATCH (p:YouthPolicy {policy_id: $policy_id})-[:SUPPORTED_BY]->(e:Evidence)
            WHERE e.supports_property IN $fields
            RETURN e.supports_property AS field, e.evidence_id AS evidence_id,
                   e.source_file AS source_file, e.source_field AS source_field,
                   e.source_locator AS locator, e.source_value AS value,
                   toString(p.application_start_date) AS start_date,
                   toString(p.application_end_date) AS end_date
            """,
            policy_id=policy_id,
            fields=fields,
            database_=searcher.database,
            routing_=RoutingControl.READ,
        )

    assert sorted(row["field"] for row in records) == sorted(fields)
    for row in records:
        field = row["field"]
        assert row["evidence_id"] == facts_by_field[field]["evidence_ref"]
        assert row["source_file"] == source_file
        assert row["source_field"] == field
        assert row["locator"] == f"/records/{source_index}/{field}"
        assert row["value"] == source[field]
        assert row["start_date"] == source["application_start_date"]
        assert row["end_date"] == source["application_end_date"]

    report = state["workflow_report"]
    assert report["status"] == "completed", report.get("composition")
    assert report["output_guard"]["status"] == "passed"
    assert deadline in report["response"]["answer"]
    (section,) = state["final_advice"]["sections"]
    assert set(section["evidence_refs"]) == {row["evidence_id"] for row in records}
