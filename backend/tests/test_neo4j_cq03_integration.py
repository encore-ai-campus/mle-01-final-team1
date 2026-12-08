"""Live CQ-03 workflow regression for rent-loan rates and their sources."""

import json
import os
from copy import deepcopy
from pathlib import Path

import pytest
from neo4j import RoutingControl

from agent.node_agents.financial_product_agent.financial_product_agent_main import (
    build_financial_product_binding,
)
from agent.node_agents.search.neo4j_searcher import Neo4jSearcher
from agent.supervisor import Supervisor
from agent.supervisor.runtime import make_input
from agent.graph.workflow import build_workflow


class VariableRateAdvice:
    def invoke(self, context, config=None):
        refs = [
            ref["ref"] for ref in context["references"]
            if ref.get("field") == "rate_options" and ref.get("rate_type") == "변동금리"
        ]
        assert len(refs) == 2
        return {
            "summary": "공시 변동금리를 안내합니다.",
            "sections": [{
                "title": "상환방식별 변동금리",
                "body": "\n".join(f"[[{ref}]]" for ref in refs),
                "refs": refs,
            }],
            "warnings": [],
        }


@pytest.mark.skipif(
    os.getenv("RUN_NEO4J_INTEGRATION") != "1",
    reason="Set RUN_NEO4J_INTEGRATION=1 to run against the configured Neo4j catalog.",
)
def test_cq03_woori_rent_loan_variable_rates_and_sources():
    product_id = "fss:rent:020000:202610:0010001:10561"
    disclosure_id = f"{product_id}:202610"
    question = "우리전세론(주택금융보증)의 변동금리 평균을 상환방식별로 알려줘"
    decision = {
        "kind": "submit_plan",
        "reason": "상환방식별 공시 금리 조회",
        "intent": {
            "purpose": question,
            "operation": "new",
            "supplied_values": {},
            "profile_update_status": "not_needed",
        },
        "execution_plan": {"tasks": [{
            "task_id": "rates",
            "agent": "product",
            "objective": question,
            "depends_on": [],
            "scenario_id": None,
            "search_spec": {
                "mode": "facts",
                "targets": [{"kind": "product_id", "id": product_id}],
                "fact_fields": ["rate_options"],
            },
        }]},
    }

    searcher = Neo4jSearcher.from_env()
    with searcher.driver as driver:
        graph = build_workflow(
            supervisor_factory=lambda: Supervisor(decide=lambda _: deepcopy(decision)),
            agents={"product": build_financial_product_binding(searcher)},
            complete=True,
            reflection_semantic=False,
            advice_model=VariableRateAdvice(),
        )
        state = graph.invoke(make_input(None, question), config={"recursion_limit": 128})
        result = state["agent_results"]["rates"]
        assert result["status"] == "completed", result["warnings"]
        assert result["data"]["search_meta"]["outcome"] == "found"
        (fact,) = result["data"]["facts"]
        assert fact["entity_ref"] == {"kind": "product_id", "id": product_id}
        assert fact["field"] == "rate_options"
        assert fact["status"] == "verified"
        variable_options = [option for option in fact["value"] if option["rate_type_code"] == "C"]
        assert sorted(option["repayment_type_code"] for option in variable_options) == ["D", "S"]

        source_file = "data/processed/loan_rates.json"
        source_rows = json.loads(
            (Path(__file__).resolve().parents[2] / source_file).read_text(encoding="utf-8-sig")
        )["records"]
        expected_sources = {"D": (0, None, "분할상환방식"), "S": (2, 4.29, "만기일시상환방식")}
        expected_evidence = {}
        for option in variable_options:
            code = option["repayment_type_code"]
            source_index, average_rate, repayment_name = expected_sources[code]
            rate_id = f"{disclosure_id}:C:{code}"
            assert option["rate_option_id"] == rate_id
            assert option["disclosure_id"] == disclosure_id
            assert option["repayment_type"] == repayment_name

            source = source_rows[source_index]
            assert source["product_id"] == product_id
            assert source["disclosure_month"] == "202610"
            assert source["rate_type_code"] == "C"
            assert source["repayment_type_code"] == code
            assert source["average_rate"] == average_rate
            assert option["average_rate_status"] == source["average_rate_status"]
            if average_rate is None:
                assert option["average_rate_status"] == "not_provided"
                assert "average_rate" not in option

            fields = {"min_rate": 4.04, "max_rate": 4.74}
            if average_rate is not None:
                assert option["average_rate_status"] == "present"
                fields["average_rate"] = average_rate
            for field, expected_value in fields.items():
                rate = option[field]
                assert rate["value"] == pytest.approx(expected_value)
                assert rate["value"] == pytest.approx(source[field])
                assert rate["unit"] == "%/year"
                expected_evidence[(rate_id, field)] = (
                    rate["evidence_ref"], f"/records/{source_index}/{field}", expected_value
                )

        records, _, _ = driver.execute_query(
            """
            MATCH (r:RateOption)-[:SUPPORTED_BY]->(e:Evidence)
            WHERE r.rate_option_id IN $rate_ids
              AND e.supports_property IN ['min_rate', 'max_rate', 'average_rate']
            RETURN r.rate_option_id AS rate_id, e.supports_property AS field,
                   e.evidence_id AS evidence_id, e.source_file AS source_file,
                   e.source_field AS source_field, e.source_locator AS locator,
                   e.source_value AS value
            """,
            rate_ids=[option["rate_option_id"] for option in variable_options],
            database_=searcher.database,
            routing_=RoutingControl.READ,
        )

    assert len(records) == len(expected_evidence)
    assert {(row["rate_id"], row["field"]) for row in records} == set(expected_evidence)
    for row in records:
        evidence_ref, locator, expected_value = expected_evidence[(row["rate_id"], row["field"])]
        assert row["evidence_id"] == evidence_ref
        assert row["source_file"] == source_file
        assert row["source_field"] == row["field"]
        assert row["locator"] == locator
        assert row["value"] == pytest.approx(expected_value)

    report = state["workflow_report"]
    assert report["status"] == "completed", report.get("composition")
    assert report["output_guard"]["status"] == "passed"
    (section,) = state["final_advice"]["sections"]
    lines = section["body"].splitlines()
    installment_line = next(line for line in lines if "분할상환방식" in line)
    lump_sum_line = next(line for line in lines if "만기일시상환방식" in line)
    assert "2026년 10월 공시" in installment_line
    assert "평균금리 미제공" in installment_line
    assert "평균금리 4.29%/년" in lump_sum_line
    assert "고정금리" not in section["body"]
    assert {record["evidence_id"] for record in records} <= set(section["evidence_refs"])
