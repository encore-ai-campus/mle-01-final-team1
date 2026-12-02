"""Measure representative, read-only Neo4j catalog lookups and save a JSON report."""

import argparse
from datetime import datetime, timezone
import json
import logging
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter


PRODUCT_QUERY = """
MATCH (p:FinancialProduct {product_id: $product_id})
    -[:HAS_DISCLOSURE]->(d:ProductDisclosure {disclosure_month: $month})
    -[:HAS_RATE_OPTION]->(r:RateOption {rate_type_code: $rate_type, term_months: $months})
    -[:SUPPORTED_BY]->(e:Evidence {supports_property: 'base_rate'})
RETURN r.base_rate AS base_rate, e.source_file AS evidence_file, e.source_locator AS evidence_locator
""".strip()

POLICY_QUERY = """
MATCH (p:YouthPolicy {policy_id: $policy_id})
    -[:HAS_BENEFIT]->(b:Benefit)
    -[:SUPPORTED_BY]->(e:Evidence {supports_property: 'description'})
RETURN p.policy_id AS policy_id, b.description AS benefit,
       e.source_file AS evidence_file, e.source_locator AS evidence_locator
""".strip()

VECTOR_QUERY = """
CALL db.index.vector.queryNodes($index, $top_k, $vector) YIELD node, score
RETURN node.policy_id AS policy_id, score
ORDER BY score DESC, policy_id
""".strip()

SEED_QUERY = """
MATCH (p:YouthPolicy {policy_id: $policy_id})
RETURN p.semantic_embedding AS embedding
""".strip()

POLICY_ID = "20261113005400214853"
VECTOR_INDEX = "youth_policy_semantic_embedding"
DIMENSIONS = 1536


def summarize_profile(plan):
    operators = []

    def visit(node, depth):
        hits = node.get("dbHits")
        operator = node["operatorType"].partition("@")[0]
        if hits is not None and (type(hits) is not int or hits < 0):
            raise ValueError(f"PROFILE returned invalid dbHits for {operator}")
        operators.append({
            "depth": depth,
            "operator": operator,
            "db_hits": hits,
            "rows": node.get("rows"),
        })
        for child in node.get("children", ()):
            visit(child, depth + 1)

    if not plan:
        raise ValueError("Neo4j did not return a PROFILE execution plan")
    visit(plan, 0)
    return sum(operator["db_hits"] for operator in operators if operator["db_hits"] is not None), operators


def measure(run, statement, parameters, expected, *, repeats, warmups):
    samples = []
    for iteration in range(warmups + repeats):
        rows, elapsed_ms, _, _, _ = run(statement, parameters)
        if not expected(rows):
            raise ValueError(f"Ordinary query {iteration + 1} did not return expected data")
        if iteration >= warmups:
            samples.append(elapsed_ms)

    rows, elapsed_ms, available_ms, consumed_ms, plan = run(f"PROFILE {statement}", parameters)
    if not expected(rows):
        raise ValueError("PROFILE did not return expected data")
    reported_db_hits, operators = summarize_profile(plan)
    missing_db_hits = sum(operator["db_hits"] is None for operator in operators)
    return {
        "query": {
            "samples_ms": samples,
            "median_ms": round(median(samples), 3),
            "p95_ms": sorted(samples)[ceil(0.95 * len(samples)) - 1],
        },
        "profile": {
            "client_ms": elapsed_ms,
            "server_result_available_ms": available_ms,
            "server_result_consumed_ms": consumed_ms,
            "db_hits": None if missing_db_hits else reported_db_hits,
            "reported_db_hits": reported_db_hits,
            "result_rows": len(rows),
            "operators": operators,
        },
    }


def benchmark(args, report):
    import neo4j
    from dotenv import dotenv_values

    settings = dotenv_values(args.credentials, interpolate=False, encoding="utf-8-sig")
    username = settings.get("NEO4J_USERNAME") or settings.get("NEO4J_USER")
    uri = settings.get("NEO4J_URI")
    password = settings.get("NEO4J_PASSWORD")
    if not (uri and username and password):
        raise ValueError("Set NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD in the credentials file")

    with neo4j.GraphDatabase.driver(uri, auth=(username, password), connection_timeout=10) as driver:
        with driver.session(database=settings.get("NEO4J_DATABASE") or "neo4j",
                            default_access_mode=neo4j.READ_ACCESS) as session:

            def run(statement, parameters):
                started = perf_counter()
                result = session.run(neo4j.Query(statement, timeout=20), parameters)
                rows = [record.values() for record in result]
                summary = result.consume()
                elapsed_ms = round((perf_counter() - started) * 1000, 3)
                if summary.query_type != "r" or summary.counters.contains_updates:
                    raise RuntimeError("Neo4j did not report a read-only query")
                report["server_agent"] = summary.server.agent
                if statement.startswith("PROFILE "):
                    for status in summary.gql_status_objects:
                        if status.is_notification:
                            report["notifications"][status.gql_status] = status.status_description
                return (rows, elapsed_ms, summary.result_available_after,
                        summary.result_consumed_after, summary.profile)

            seed_rows, *_ = run(SEED_QUERY, {"policy_id": POLICY_ID})
            if len(seed_rows) != 1 or not isinstance(seed_rows[0][0], list):
                raise ValueError("Expected one stored policy embedding")
            vector = seed_rows[0][0]
            if len(vector) != DIMENSIONS or not any(vector):
                raise ValueError("Unexpected dimensions or all-zero policy embedding")

            product_parameters = {
                "product_id": "fss:deposit:0010001:WR0001B", "month": "202610",
                "rate_type": "S", "months": 12,
            }
            policy_parameters = {"policy_id": POLICY_ID}
            vector_parameters = {"index": VECTOR_INDEX, "top_k": 10}
            cases = (
                ("deposit_rate_evidence", PRODUCT_QUERY, product_parameters, product_parameters,
                 lambda rows: rows == [[3.6, "data/processed/deposit_rates.json", "/records/3/base_rate"]]),
                ("policy_benefit_evidence", POLICY_QUERY, policy_parameters, policy_parameters,
                 lambda rows: len(rows) == 1 and rows[0][0] == POLICY_ID and bool(rows[0][1])
                 and rows[0][2] == "data/processed/youth_policy.json" and bool(rows[0][3])),
                ("policy_vector_top_10", VECTOR_QUERY, {**vector_parameters, "vector": vector},
                 {**vector_parameters, "seed_policy_id": POLICY_ID, "dimensions": DIMENSIONS},
                 lambda rows: len(rows) == vector_parameters["top_k"]
                 and any(row[0] == POLICY_ID for row in rows)),
            )
            for name, statement, parameters, report_parameters, expected in cases:
                try:
                    metrics = measure(run, statement, parameters, expected,
                                      repeats=args.repeats, warmups=args.warmups)
                except ValueError as exc:
                    raise ValueError(f"{name}: {exc}") from exc
                report["cases"][name] = {"parameters": report_parameters, **metrics}

    report["driver_version"] = neo4j.__version__


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credentials", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=30)
    parser.add_argument("--warmups", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1 or args.warmups < 0:
        parser.error("repeats must be at least 1 and warmups must be non-negative")

    # Record PROFILE notifications in the report without logging during timed queries.
    logging.getLogger("neo4j.notifications").disabled = True
    report = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "warmups_per_case": args.warmups,
        "repeats_per_case": args.repeats,
        "passed": False,
        "cases": {},
        "notifications": {},
    }
    try:
        benchmark(args, report)
        report["passed"] = True
    except Exception as exc:
        report["error_type"] = type(exc).__name__
        raise
    finally:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
