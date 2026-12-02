"""Compare Neo4j with the full processed dataset using read-only queries."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import runpy
import sys
import traceback


# Directed patterns written by the financial product and youth policy loader.
CATALOG_RELATIONSHIPS = {
    ("FinancialProduct", "HAS_DISCLOSURE", "ProductDisclosure"),
    ("FinancialProduct", "HAS_PRODUCT_TYPE", "ProductType"),
    ("FinancialProduct", "OFFERED_BY", "Institution"),
    ("ProductDisclosure", "HAS_RATE_OPTION", "RateOption"),
    ("YouthPolicy", "HAS_BENEFIT", "Benefit"),
    ("YouthPolicy", "APPLIES_TO", "Region"),
    ("YouthPolicy", "OPERATED_BY", "Institution"),
    ("FinancialProduct", "SUPPORTED_BY", "Evidence"),
    ("RateOption", "SUPPORTED_BY", "Evidence"),
    ("YouthPolicy", "SUPPORTED_BY", "Evidence"),
    ("Benefit", "SUPPORTED_BY", "Evidence"),
}


def graph_integrity_checks(query, identity_keys):
    isolated = query("""
        MATCH (n)
        WHERE NOT EXISTS { MATCH (n)--() }
        RETURN labels(n), count(*)
    """)
    isolated_by_labels = [
        {"labels": sorted(labels), "count": count}
        for labels, count in isolated
    ]
    isolated_count = sum(row["count"] for row in isolated_by_labels)

    identifiers = query("""
        MATCH (n)
        UNWIND [label IN labels(n) WHERE label IN keys($identity_keys)] AS label
        WITH label, n[$identity_keys[label]] AS identifier, count(*) AS copies
        WITH label, copies, CASE
            WHEN identifier IS NULL THEN 'missing'
            WHEN identifier IS NOT :: STRING THEN 'invalid_type'
            WHEN trim(identifier) = '' THEN 'missing'
            ELSE 'valid'
        END AS status
        RETURN label,
               sum(CASE WHEN status = 'missing' THEN copies ELSE 0 END),
               sum(CASE WHEN status = 'invalid_type' THEN copies ELSE 0 END),
               sum(CASE WHEN status = 'valid' THEN copies - 1 ELSE 0 END)
        ORDER BY label
    """, identity_keys=identity_keys)
    identifiers_by_label = {
        label: {"missing": missing, "invalid_type": invalid_type, "duplicate": duplicate}
        for label, missing, invalid_type, duplicate in identifiers
    }
    identifier_totals = {
        field: sum(row[field] for row in identifiers_by_label.values())
        for field in ("missing", "invalid_type", "duplicate")
    }

    relationships = query("""
        MATCH (source)-[r]->(target)
        WITH source, type(r) AS relationship_type, target, count(*) AS copies
        RETURN labels(source), relationship_type, labels(target),
               sum(copies), sum(copies - 1)
    """)
    patterns = []
    for source_labels, relationship_type, target_labels, count, duplicate in relationships:
        allowed = (
            len(source_labels) == len(target_labels) == 1
            and (source_labels[0], relationship_type, target_labels[0]) in CATALOG_RELATIONSHIPS
        )
        patterns.append({
            "source_labels": sorted(source_labels), "type": relationship_type,
            "target_labels": sorted(target_labels), "count": count,
            "duplicate_count": duplicate, "allowed": allowed,
        })
    invalid_pattern_count = sum(row["count"] for row in patterns if not row["allowed"])
    duplicate_count = sum(row["duplicate_count"] for row in patterns)
    return {
        "isolated_nodes": {
            "count": isolated_count, "by_labels": sorted(isolated_by_labels, key=lambda row: row["labels"]),
            "passed": isolated_count == 0,
        },
        "node_identifiers": {
            **identifier_totals, "by_label": identifiers_by_label,
            "passed": not any(identifier_totals.values()),
        },
        "relationship_integrity": {
            "relationships_checked": sum(row["count"] for row in patterns),
            "invalid_pattern_count": invalid_pattern_count, "duplicate_count": duplicate_count,
            "by_pattern": sorted(patterns, key=lambda row: (row["source_labels"], row["type"], row["target_labels"])),
            "passed": invalid_pattern_count == duplicate_count == 0,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True, help="Team repository data/processed folder")
    parser.add_argument("--credentials", type=Path, required=True, help="Neo4j credentials file")
    parser.add_argument("--embedding-script", type=Path, help="Trusted embed_youth_policy.py path (defaults to the team repository's scripts folder)")
    parser.add_argument("--report", type=Path, help="Optional JSON report path")
    args = parser.parse_args()

    report = {"checked_at": datetime.now().astimezone().isoformat(), "checks": {}}
    checks = report["checks"]
    try:
        verify(args, report)
    except Exception as error:
        checks["execution"] = {"passed": False, "error": f"{type(error).__name__}: {error}"}
        traceback.print_exc()

    report["passed"] = all(
        not any(result.get(field) for field in ("missing", "extra", "duplicate", "mismatch"))
        and result.get("passed", True)
        for result in checks.values()
    )
    if args.report is not None:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("passed", report["passed"], flush=True)
    return 0 if report["passed"] else 1


def verify(args, report):
    from neo4j_ingest import (
        KEYS, POLICY_EVIDENCE, PRODUCT_EVIDENCE, RATE_EVIDENCE, QueryAPI,
        graph_counts, prepare, read_rows,
    )
    from neo4j_embed_policies import DIMENSIONS, MODEL, find_index

    source = args.data_dir
    data = prepare(source, sample=False)
    api = QueryAPI(args.credentials, read_only=True)
    checks = report["checks"]
    source_rows = {
        name: read_rows(source, name)
        for name in ("deposit_products", "savings_products", "loan_products",
                     "deposit_rates", "savings_rates", "loan_rates", "youth_policy")
    }
    source_policies = {row["policy_id"]: row for row in source_rows["youth_policy"]}

    def query(cypher, **params):
        values, counters = api.query(cypher, params)
        if any(counters.get(key, 0) for key in (
            "nodesCreated", "relationshipsCreated", "propertiesSet",
            "nodesDeleted", "relationshipsDeleted", "constraintsAdded", "indexesAdded",
        )):
            raise RuntimeError("The query unexpectedly reported database changes")
        return values

    def compare(name, expected, actual_rows):
        actual = {}
        duplicates = []
        for row in actual_rows:
            key = row[0]
            if key in actual:
                duplicates.append(key)
            actual[key] = list(row[1:])
        missing = expected.keys() - actual.keys()
        extra = actual.keys() - expected.keys()
        mismatches = [key for key in expected.keys() & actual.keys() if expected[key] != actual[key]]
        checks[name] = {
            "expected": len(expected), "observed": len(actual_rows), "missing": len(missing),
            "extra": len(extra), "duplicate": len(duplicates), "mismatch": len(mismatches),
            "sample_problem_ids": list(missing)[:3] + list(extra)[:3] + duplicates[:3] + mismatches[:3],
        }
        print(name, json.dumps(checks[name], ensure_ascii=True), flush=True)

    def node_group(label, expected, relationship_projections=()):
        key = KEYS[label]
        fields = sorted({field for props, edges in expected.values() for field in props})
        projection = (
            f"MATCH (n:{label}) RETURN n.{key}, "
            "[field IN $fields | CASE WHEN field ENDS WITH '_date' "
            "THEN toString(n[field]) ELSE n[field] END]"
        )
        if relationship_projections:
            projection += ", " + ", ".join(relationship_projections)
        rows = []
        for identifier, props, *edges in query(projection, fields=fields):
            rows.append([identifier, props, *(sorted(edge) for edge in edges)])
        compare(label, {
            identifier: [[props.get(field) for field in fields], *(sorted(edge) for edge in edges)]
            for identifier, (props, edges) in expected.items()
        }, rows)

    actual_nodes, actual_edges = graph_counts(api)
    checks["counts"] = {"expected_nodes": data.nodes, "observed_nodes": actual_nodes,
                        "expected_relationships": data.relationships, "observed_relationships": actual_edges,
                        "passed": actual_nodes == data.nodes and actual_edges == data.relationships}

    constraints = query("SHOW CONSTRAINTS YIELD type, labelsOrTypes, properties RETURN type, labelsOrTypes, properties")
    unique = {
        (labels[0], fields[0]) for kind, labels, fields in constraints
        if kind in {"UNIQUENESS", "NODE_PROPERTY_UNIQUENESS"} and len(labels) == len(fields) == 1
    }
    checks["uniqueness_constraints"] = {"expected": len(KEYS), "missing": sorted(set(KEYS.items()) - unique)}
    print("Counts and uniqueness constraints read", flush=True)
    checks.update(graph_integrity_checks(query, KEYS))

    node_group("FinancialProduct", {
        p["id"]: (p["props"], (
            [p["dataset"]],
            [source_rows[f'{p["dataset"]}_products'][p["idx"]]["institution_id"]],
            [p["disclosure_id"]],
        ))
        for p in data.products
    }, (
        "[(n)-[:HAS_PRODUCT_TYPE]->(t:ProductType) | t.product_type_code]",
        "[(n)-[:OFFERED_BY]->(i:Institution) | i.institution_id]",
        "[(n)-[:HAS_DISCLOSURE]->(d:ProductDisclosure) | d.disclosure_id]",
    ))
    node_group("ProductDisclosure", {
        p["disclosure_id"]: (p["disclosure"], ([r["rate_id"] for r in p["rates"]],))
        for p in data.products
    }, ("[(n)-[:HAS_RATE_OPTION]->(r:RateOption) | r.rate_option_id]",))
    node_group("RateOption", {
        r["rate_id"]: (r["props"], ()) for p in data.products for r in p["rates"]
    })
    node_group("ProductType", {
        p["dataset"]: ({"product_type_name": p["product_type_name"]}, ()) for p in data.products
    })
    node_group("Institution", {
        i["institution_id"]: (i, ()) for i in data.institutions
    })

    def policy_relationships(policy, benefit_id):
        region_codes = sorted(set(policy.get("region_code") or []))
        operator = policy.get("operating_institution_id") or None
        return [benefit_id], region_codes, [operator] if operator is not None else []

    node_group("YouthPolicy", {
        q["id"]: (q["props"], policy_relationships(source_policies[q["id"]], q["benefit_id"]))
        for q in data.policies
    }, (
        "[(n)-[:HAS_BENEFIT]->(b:Benefit) | b.benefit_id]",
        "[(n)-[:APPLIES_TO]->(r:Region) | r.region_code]",
        "[(n)-[:OPERATED_BY]->(i:Institution) | i.institution_id]",
    ))
    node_group("Benefit", {q["benefit_id"]: (q["benefit"], ()) for q in data.policies})
    node_group("Region", {
        code: ({}, ()) for row in source_policies.values() for code in (row.get("region_code") or [])
    })

    expected = {}
    dropped = []

    def evidence(dataset, file_name, index, record_key, owner_label, owner_key, fields, values):
        for field in fields:
            original_field = {"description": "support_content",
                              "delivery_method": "policy_provision_method_code"}.get(field, field)
            original_value = source_rows[file_name][index].get(original_field)
            if values.get(field) is None:
                if original_value not in (None, "", [], {}):
                    dropped.append(f"{dataset}|{record_key}|{original_field}")
                continue
            prepared_value = json.loads(values[field]) if field == "join_method" else values[field]
            if prepared_value != original_value:
                raise ValueError(f"Prepared value differs from source at {file_name}/records/{index}/{original_field}")
            key = f"{dataset}|{record_key}|{field}|processed"
            if key in expected:
                raise ValueError(f"Duplicate expected Evidence ID: {key}")
            expected[key] = [
                dataset, f"data/processed/{file_name}.json", record_key,
                original_field, field, values[field], f"/records/{index}/{original_field}",
                [[owner_label, owner_key]],
            ]

    for p in data.products:
        kind = p["dataset"]
        props = dict(p["props"])
        if props.get("join_method") is not None:
            props["join_method"] = p["join_method_json"]
        evidence(kind, f"{kind}_products", p["idx"], p["id"], "FinancialProduct", p["id"], PRODUCT_EVIDENCE, props)
        for r in p["rates"]:
            evidence(kind, f"{kind}_rates", r["idx"], r["rate_id"], "RateOption", r["rate_id"], RATE_EVIDENCE, r["props"])
    for q in data.policies:
        evidence("youth_policy", "youth_policy", q["idx"], q["id"], "YouthPolicy", q["id"], POLICY_EVIDENCE, q["props"])
        evidence("youth_policy", "youth_policy", q["idx"], q["id"], "Benefit", q["benefit_id"],
                 ("description", "delivery_method"), q["benefit"])

    checks["dropped_source_values"] = {"count": len(dropped), "sample": dropped[:5], "passed": not dropped}
    print("dropped_source_values", json.dumps(checks["dropped_source_values"]), flush=True)
    if len(expected) != data.nodes["Evidence"]:
        raise ValueError("Expected Evidence rows differ from the ingestion count")
    actual_evidence = []
    after = ""
    while True:
        rows = query("""
            MATCH (e:Evidence)
            WHERE e.evidence_id > $after
            WITH e ORDER BY e.evidence_id LIMIT 3000
            RETURN e.evidence_id, e.source_dataset, e.source_file, e.source_record_key,
                   e.source_field, e.supports_property, e.source_value, e.source_locator,
                   [(n)-[:SUPPORTED_BY]->(e) |
                       [head(labels(n)), coalesce(n.product_id, n.rate_option_id, n.policy_id, n.benefit_id)]]
            ORDER BY e.evidence_id
        """, after=after)
        if not rows:
            break
        actual_evidence.extend(rows)
        after = rows[-1][0]
        if len(rows) < 3000:
            break
    compare("Evidence", expected, actual_evidence)

    embedding_script = args.embedding_script or source.resolve().parents[1] / "scripts" / "embed_youth_policy.py"
    policy_rows = source_rows["youth_policy"]
    previous_path = sys.path.copy()
    try:
        sys.path.insert(0, str(embedding_script.resolve().parent))
        embedding_generator = runpy.run_path(str(embedding_script))
        if (embedding_generator["MODEL"], embedding_generator["DIMENSIONS"]) != (MODEL, DIMENSIONS):
            raise ValueError("The embedding generator and importer disagree on the model or dimensions")
        hashes, _ = embedding_generator["prepare"](policy_rows)
    finally:
        sys.path[:] = previous_path
    compare("embedding_hash", {
        row["policy_id"]: [digest] for row, digest in zip(policy_rows, hashes, strict=True)
    }, query("MATCH (p:YouthPolicy) RETURN p.policy_id, p.embedding_hash"))

    vector_coverage = query("""
        MATCH (p:YouthPolicy)
        RETURN count(p), count(p.semantic_embedding), sum(CASE
            WHEN size(p.semantic_embedding) = $dimensions AND p.embedding_model = $model
                 AND p.embedding_hash IS NOT NULL THEN 1 ELSE 0 END),
            sum(CASE WHEN any(x IN p.semantic_embedding WHERE x <> 0) THEN 1 ELSE 0 END)
    """, dimensions=DIMENSIONS, model=MODEL)[0]
    index = find_index(api)
    checks["policy_embeddings"] = {
        "policies": vector_coverage[0], "with_embedding": vector_coverage[1],
        "with_expected_dimensions_and_metadata": vector_coverage[2],
        "with_nonzero_embedding": vector_coverage[3],
        "expected_dimensions": DIMENSIONS, "index": index,
        "passed": vector_coverage == [len(data.policies)] * 4 and index is not None and index[1] == "ONLINE",
    }
    report["source_coverage_notes"] = {
        "products_by_type": dict(Counter(p["dataset"] for p in data.products)),
        "products_without_rate_options_by_type": dict(Counter(p["dataset"] for p in data.products if not p["rates"])),
        "policies_without_region_codes": sum(not row.get("region_code") for row in policy_rows),
        "policies_without_operator_code": sum(not row.get("operating_institution_id") for row in policy_rows),
        "institution_codes_with_conflicting_source_names": len(data.name_conflicts),
        "loan_options_without_average_rate": sum(
            r["props"].get("average_rate") is None
            for p in data.products if p["dataset"] == "loan" for r in p["rates"]
        ),
    }
    print("policy_embeddings", json.dumps(checks["policy_embeddings"]), flush=True)
    print("source_coverage_notes", json.dumps(report["source_coverage_notes"]), flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
