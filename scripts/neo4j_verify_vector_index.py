"""Verify the policy vector index and record read-only search evidence."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys


SEED_POLICY_IDS = (
    "20261113005400214853",
    "20261006005400213910",
    "20261111005400214817",
)
TOP_K = 10
INDEX_COLUMNS = (
    "name", "state", "population_percent", "entity_type", "labels",
    "properties", "index_provider", "options",
)
INDEX_QUERY = """
SHOW VECTOR INDEXES
YIELD name, state, populationPercent, entityType, labelsOrTypes, properties, indexProvider, options
WHERE name = $index_name
RETURN name, state, populationPercent, entityType, labelsOrTypes, properties, indexProvider, options
"""
EMBEDDING_QUERY = """
MATCH (p:YouthPolicy)
RETURN p.policy_id, p.embedding_model, size(p.semantic_embedding),
       coalesce(any(value IN p.semantic_embedding WHERE value <> 0), false)
"""
SEARCH_QUERY = """
MATCH (seed:YouthPolicy {policy_id: $policy_id})
WHERE seed.semantic_embedding IS NOT NULL
WITH seed.semantic_embedding AS embedding
CALL db.index.vector.queryNodes($index_name, $top_k, embedding) YIELD node, score
RETURN node.policy_id, score
ORDER BY score DESC, node.policy_id
"""


def verify(api, expected_ids, *, index_name, model, dimensions):
    index_rows, _ = api.query(INDEX_QUERY, {"index_name": index_name})
    observed_index = dict(zip(INDEX_COLUMNS, index_rows[0], strict=True)) if len(index_rows) == 1 else None
    config = observed_index["options"].get("indexConfig", {}) if observed_index else {}
    index_passed = bool(
        observed_index
        and observed_index["state"] == "ONLINE"
        and observed_index["population_percent"] == 100
        and observed_index["entity_type"] == "NODE"
        and observed_index["labels"] == ["YouthPolicy"]
        and observed_index["properties"] == ["semantic_embedding"]
        and config.get("vector.dimensions") == dimensions
        and str(config.get("vector.similarity_function")).lower() == "cosine"
    )
    index = {
        "matched_index_count": len(index_rows),
        "observed": observed_index,
        "passed": index_passed,
    }

    rows, _ = api.query(EMBEDDING_QUERY)
    observed_ids = {identifier for identifier, *_ in rows}
    groups = Counter((stored_model, size) for _, stored_model, size, _ in rows)
    matching = sum(
        stored_model == model and size == dimensions and nonzero for _, stored_model, size, nonzero in rows
    )
    missing_ids = len(expected_ids - observed_ids)
    unexpected_ids = len(observed_ids - expected_ids)
    duplicate_ids = len(rows) - len(observed_ids)
    coverage = {
        "expected_policy_count": len(expected_ids),
        "observed_policy_count": len(rows),
        "missing_policy_ids": missing_ids,
        "unexpected_policy_ids": unexpected_ids,
        "duplicate_policy_ids": duplicate_ids,
        "with_embedding": sum(size is not None for _, _, size, _ in rows),
        "matching_nonzero_vectors": matching,
        "model_dimension_groups": [
            {"model": stored_model, "dimensions": size, "policy_count": count}
            for (stored_model, size), count in sorted(groups.items(), key=lambda item: str(item[0]))
        ],
        "passed": bool(expected_ids) and not (missing_ids or unexpected_ids or duplicate_ids)
        and matching == len(expected_ids),
    }

    runs = []
    if index_passed:
        for seed_id in SEED_POLICY_IDS:
            neighbors, _ = api.query(SEARCH_QUERY, {
                "index_name": index_name, "top_k": TOP_K, "policy_id": seed_id,
            })
            seed_rank = next(
                (rank for rank, (identifier, _) in enumerate(neighbors, 1) if identifier == seed_id), None
            )
            seed_score = neighbors[seed_rank - 1][1] if seed_rank is not None else None
            runs.append({
                "seed_policy_id": seed_id, "returned": len(neighbors),
                "seed_rank": seed_rank, "seed_score": seed_score,
                "neighbors": [{"policy_id": identifier, "score": score} for identifier, score in neighbors],
                "passed": len(neighbors) == TOP_K and seed_score is not None and 0.99 < seed_score <= 1,
            })
    search = {
        "top_k": TOP_K, "runs": runs, "skipped": not index_passed,
        "passed": index_passed and all(run["passed"] for run in runs),
    }
    return {
        "expected": {"index_name": index_name, "model": model, "dimensions": dimensions, "similarity": "cosine"},
        "index": index,
        "policy_embeddings": coverage,
        "search": search,
        "passed": index["passed"] and coverage["passed"] and search["passed"],
    }


def main():
    from neo4j_embed_policies import DIMENSIONS, INDEX_NAME, MODEL
    from neo4j_ingest import QueryAPI, read_rows

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--credentials", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = {"checked_at": datetime.now().astimezone().isoformat(), "passed": False}
    try:
        policies = read_rows(args.data_dir, "youth_policy")
        expected_ids = {row["policy_id"] for row in policies}
        if len(expected_ids) != len(policies) or None in expected_ids:
            raise ValueError("Expected policy IDs must be present and unique")
        api = QueryAPI(args.credentials, read_only=True)
        report.update(verify(api, expected_ids, index_name=INDEX_NAME, model=MODEL, dimensions=DIMENSIONS))
    except Exception as exc:
        report["error_type"] = type(exc).__name__
        print(f"Vector index verification failed: {exc}", file=sys.stderr)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8")
    print("passed", report["passed"])
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
