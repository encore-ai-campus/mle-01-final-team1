"""Apply the catalog schema and run the existing Neo4j loader twice on a fresh local DB."""

import argparse
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from time import perf_counter
from urllib.parse import urlsplit


HERE = Path(__file__).resolve().parent
SCHEMA = HERE / "neo4j_sample_30_schema.cypher"
LOADER = HERE / "neo4j_ingest.py"
NODE_PAGE_SIZE = 1000
RELATIONSHIP_BATCH_SIZE = 1000
WRITE_FIELDS = ("nodesCreated", "relationshipsCreated")


def validate_local_uri(uri):
    parts = urlsplit(uri)
    if (parts.scheme != "http" or parts.hostname != "127.0.0.1" or not parts.port
            or parts.username is not None or parts.password is not None
            or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ValueError("Use an explicit HTTP address of the form http://127.0.0.1:PORT")


def canonical_rows(rows):
    lines = sorted(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
                   for row in rows)
    return "".join(line + "\n" for line in lines).encode("utf-8")


def parse_write_counters(stdout):
    prefix = "write counters: "
    counter_lines = [line[len(prefix):] for line in stdout.splitlines() if line.startswith(prefix)]
    if len(counter_lines) != 1:
        raise ValueError("Expected one write-counter line from the loader")
    counters = json.loads(counter_lines[0])
    if any(type(counters.get(key)) is not int or counters[key] < 0 for key in WRITE_FIELDS):
        raise ValueError("Loader write counters were missing or invalid")
    return {key: counters[key] for key in WRITE_FIELDS}


def compare_runs(first, second, expected_counts):
    initial, repeated = first["snapshot"], second["snapshot"]
    checks = {
        "counts_match": initial["counts"] == repeated["counts"] == expected_counts,
        "node_ids_and_properties_match": initial["nodes"] == repeated["nodes"],
        "relationship_endpoints_and_properties_match": initial["relationships"] == repeated["relationships"],
        "cq_results_match": initial["queries"] == repeated["queries"],
        "first_write_counts_match": first["write_counters"] == {
            "nodesCreated": sum(expected_counts["nodes"].values()),
            "relationshipsCreated": sum(expected_counts["relationships"].values()),
        },
        "repeat_created_no_elements": second["write_counters"] == dict.fromkeys(WRITE_FIELDS, 0),
    }
    return {**checks, "passed": all(checks.values())}


def fingerprint_graph(api, identity_fields, relationship_patterns, counts):
    node_fingerprints, node_ids = {}, {}
    for label, identity in identity_fields.items():
        digest = sha256()
        ids = []
        after = ""
        while True:
            rows, _ = api.query(f"""
                MATCH (n:{label}) WHERE n.{identity} > $after
                RETURN n.{identity}, properties(n) ORDER BY n.{identity} LIMIT $limit
            """, {"after": after, "limit": NODE_PAGE_SIZE})
            digest.update(canonical_rows(rows))
            ids.extend(row[0] for row in rows)
            if len(rows) < NODE_PAGE_SIZE:
                break
            after = rows[-1][0]
        if len(ids) != counts["nodes"].get(label, 0):
            raise ValueError(f"Fingerprint count differs for node label {label}")
        node_ids[label] = ids
        node_fingerprints[label] = {"records": len(ids), "sha256": digest.hexdigest()}

    relationship_fingerprints = {}
    fingerprints_by_type = Counter()
    for source, kind, target in sorted(relationship_patterns):
        source_key, target_key = identity_fields[source], identity_fields[target]
        digest = sha256()
        records = 0
        for offset in range(0, len(node_ids[source]), RELATIONSHIP_BATCH_SIZE):
            ids = node_ids[source][offset:offset + RELATIONSHIP_BATCH_SIZE]
            rows, _ = api.query(f"""
                UNWIND $ids AS identity
                MATCH (s:{source} {{{source_key}: identity}})-[r:{kind}]->(o:{target})
                RETURN s.{source_key}, o.{target_key}, properties(r)
            """, {"ids": ids})
            digest.update(canonical_rows(rows))
            records += len(rows)
        key = f"{source}|{kind}|{target}"
        relationship_fingerprints[key] = {"records": records, "sha256": digest.hexdigest()}
        fingerprints_by_type[kind] += records
    if fingerprints_by_type != Counter(counts["relationships"]):
        raise ValueError("Relationship fingerprints do not cover all counted relationships")
    return node_fingerprints, relationship_fingerprints


def source_fingerprints(data_dir, datasets):
    files = {f"data/processed/{name}.json": data_dir / f"{name}.json" for name in datasets}
    for script in (LOADER, SCHEMA, HERE / "neo4j_sample_30_load.cypher",
                   HERE / "neo4j_verify_cq.py", HERE / "neo4j_verify_full.py", Path(__file__).resolve()):
        files[f"scripts/{script.name}"] = script
    return {label: sha256(path.read_bytes()).hexdigest() for label, path in sorted(files.items())}


def collect_snapshot(api, prepared_source, identity_fields, patterns):
    from neo4j_ingest import graph_counts
    from neo4j_verify_cq import verify as verify_cq

    nodes, relationships = graph_counts(api)
    counts = {"nodes": nodes, "relationships": relationships}
    node_fingerprints, relationship_fingerprints = fingerprint_graph(api, identity_fields, patterns, counts)
    cq_report = {"cases": {}}
    verify_cq(api, prepared_source, cq_report)
    if not cq_report["passed"]:
        raise ValueError("A representative CQ returned unexpected data or Evidence")
    queries = {
        "summary": cq_report["summary"],
        "cases": {name: {"status": case["status"], "observed_rows": case["observed_row_count"]}
                  for name, case in cq_report["cases"].items()},
        "cq01_observed": cq_report["cases"]["CQ-01"]["observed_sample"],
        "cq06_observed": cq_report["cases"]["CQ-06"]["observed_sample"],
    }
    return {"counts": counts, "nodes": node_fingerprints,
            "relationships": relationship_fingerprints, "queries": queries}


def verify_reload(args, report):
    from neo4j_ingest import KEYS, QueryAPI, prepare, read_rows
    from neo4j_verify_cq import DATASETS
    from neo4j_verify_full import CATALOG_RELATIONSHIPS

    os.environ["NEO4J_URI"] = args.uri
    os.environ["NEO4J_DATABASE"] = "neo4j"
    os.environ["NO_PROXY"] = "127.0.0.1"
    read_api = QueryAPI(None, read_only=True)
    [[version, edition]], _ = read_api.query(
        "CALL dbms.components() YIELD versions, edition RETURN versions[0], edition"
    )
    [[initial_node_count]], _ = read_api.query("MATCH (n) RETURN count(n)")
    constraints, _ = read_api.query("SHOW CONSTRAINTS YIELD name RETURN name")
    indexes, _ = read_api.query("SHOW INDEXES YIELD type WHERE type <> 'LOOKUP' RETURN type")
    report["environment"] = {
        "neo4j_version": version, "neo4j_edition": edition,
        "python_version": platform.python_version(), "operating_system": platform.system(),
        "database": "neo4j", "target_scope": "loopback HTTP",
    }
    report["initial_state"] = {
        "nodes": initial_node_count, "constraints": len(constraints), "non_lookup_indexes": len(indexes),
    }
    if initial_node_count or constraints or indexes:
        raise ValueError("The verification database must start with no graph data or application schema")

    report["source_sha256"] = source_fingerprints(args.data_dir, DATASETS)
    data = prepare(args.data_dir, sample=False)
    expected_counts = {"nodes": data.nodes, "relationships": data.relationships}
    report["expected_counts"] = expected_counts
    prepared_source = {name: read_rows(args.data_dir, name) for name in DATASETS}
    commands = [command.strip() for command in SCHEMA.read_text(encoding="utf-8").split(";") if command.strip()]
    write_api = QueryAPI(None)
    for command in commands:
        write_api.query(command)
    write_api.query("CALL db.awaitIndexes(30)")
    report["schema_statements_applied"] = len(commands)

    command = [sys.executable, "-B", "-X", "utf8", str(LOADER), "--data-dir", str(args.data_dir),
               "--mode", "load", "--batch-size", str(args.batch_size)]
    report["loader_arguments"] = ["--mode", "load", "--batch-size", str(args.batch_size)]
    for name in ("first_load", "same_input_reload"):
        print(f"Starting {name}", flush=True)
        started = perf_counter()
        result = subprocess.run(command, capture_output=True, encoding="utf-8", timeout=300)
        phase = {
            "loader_elapsed_seconds": round(perf_counter() - started, 3),
            "loader_exit_code": result.returncode,
            "loader_stdout": result.stdout.splitlines(),
            "loader_stderr": result.stderr.splitlines(),
        }
        report[name] = phase
        if result.returncode:
            raise RuntimeError(f"{name}: the loader returned exit code {result.returncode}")
        phase["write_counters"] = parse_write_counters(result.stdout)
        print(f"{name} write counters {phase['write_counters']}", flush=True)
        phase["snapshot"] = collect_snapshot(read_api, prepared_source, KEYS, CATALOG_RELATIONSHIPS)

    report["comparison"] = compare_runs(report["first_load"], report["same_input_reload"], expected_counts)
    report["source_unchanged_between_runs"] = report["source_sha256"] == source_fingerprints(args.data_dir, DATASETS)
    report["passed"] = report["comparison"]["passed"] and report["source_unchanged_between_runs"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", required=True, help="HTTP URL for a fresh Neo4j on 127.0.0.1")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--batch-size", type=int, default=60)
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("batch-size must be positive")
    report = {"checked_at": datetime.now().astimezone().isoformat(), "passed": False}
    try:
        validate_local_uri(args.uri)
        verify_reload(args, report)
    except Exception as error:
        report["error_type"] = type(error).__name__
        print(f"Reload verification failed: {error}", file=sys.stderr)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8")
    print("passed", report["passed"], flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
