import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
ONTOLOGY = ROOT / "ontology" / "ontology_relations.csv"
CLI = ROOT / "scripts" / "extract_knowledge_triples.py"
PRODUCT = {
    "chunk_id": "CHK-product",
    "evidence_id": "EVD-product",
    "chunk_type": "product_overview",
    "text": "금융상품 예시예금은 예시은행의 예금 상품이다.",
    "source_file": "deposit_products.json",
    "source_path": "records[0]",
    "source_record_id": "fss:deposit:0001000:example",
    "metadata": {
        "product_id": "fss:deposit:0001000:example",
        "institution_id": "0001000",
        "institution_name": "예시은행",
        "product_type": "예금",
    },
    "dataset": "deposit",
}
POLICY = {
    "chunk_id": "CHK-policy",
    "evidence_id": "EVD-policy",
    "chunk_type": "policy_benefit",
    "text": "청년정책 예시정책의 지원내용은 월 20만원을 현금으로 지급하며, 지원 규모는 미제공이다.",
    "source_file": "youth_policy.json",
    "source_path": "records[3].policy_benefit",
    "source_record_id": "20260101000000000001",
    "metadata": {"policy_id": "20260101000000000001", "support_content": "월 20만원을 현금으로 지급"},
    "dataset": "youth_policy",
}


def proposal(subject, predicate, object_, mention, quote):
    return {
        "subject": {"label": subject[0], "id": subject[1]},
        "predicate": predicate,
        "object": {"label": object_[0], "id": object_[1]},
        "object_mention": mention,
        "evidence_quote": quote,
    }


BANK_EDGE = proposal(
    ("FinancialProduct", "fss:deposit:0001000:example"),
    "OFFERED_BY", ("Institution", "0001000"), "예시은행", PRODUCT["text"],
)
BENEFIT_EDGE = proposal(
    ("YouthPolicy", "20260101000000000001"),
    "HAS_BENEFIT", ("Benefit", "20260101000000000001:001"),
    "월 20만원", "월 20만원을 현금으로 지급",
)


class FixtureClient:
    def __init__(self, *replies):
        self.replies = iter(replies)

    def complete_json(self, *, system_prompt, user_prompt, model):
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return {"data": {"triples": reply}, "usage": {"total_tokens": 90}}


class LlmKnowledgeExtractionTests(unittest.TestCase):
    def test_command_exposes_help_without_credentials(self):
        result = subprocess.run([sys.executable, "-X", "utf8", str(CLI), "--help"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--chunks", result.stdout)

    def test_extraction_deduplicates_triples_but_keeps_distinct_grounded_sources(self):
        from backend.services.llm_knowledge_extractor import extract_knowledge, load_relation_shapes

        second = {**PRODUCT, "chunk_id": "CHK-second", "evidence_id": "EVD-second",
                  "source_path": "records[4]"}
        report = extract_knowledge(
            [PRODUCT, second], relation_shapes=load_relation_shapes(ONTOLOGY),
            client=FixtureClient([BANK_EDGE, BANK_EDGE], [BANK_EDGE]), model="fixture-model",
        )
        (row,) = report["triples"]
        self.assertEqual(row["subject"], BANK_EDGE["subject"])
        self.assertEqual(row["predicate"], "OFFERED_BY")
        self.assertEqual(row["object"], {"label": "Institution", "id": "0001000"})
        self.assertEqual(row["review_status"], "unreviewed")
        self.assertEqual([item["evidence_id"] for item in row["evidence"]], ["EVD-product", "EVD-second"])
        first = row["evidence"][0]
        self.assertEqual(first["source_record_id"], "fss:deposit:0001000:example")
        self.assertEqual(first["source_path"], "records[0]")
        self.assertEqual(first["quote"], PRODUCT["text"])
        self.assertEqual(PRODUCT["text"][first["chunk_start"]:first["chunk_end"]], first["quote"])
        self.assertEqual(report["duplicate_proposals"], 1)

    def test_extraction_rejects_wrong_ids_relationship_direction_and_unfounded_quotes(self):
        from backend.services.llm_knowledge_extractor import extract_knowledge, load_relation_shapes

        wrong_id = {**BANK_EDGE, "object": {"label": "Institution", "id": "0002000"}}
        reversed_edge = {**BANK_EDGE, "subject": BANK_EDGE["object"], "object": BANK_EDGE["subject"]}
        invented_quote = {**BANK_EDGE, "evidence_quote": "예시은행의 새 상품이라는 설명이다."}
        wrong_mention = {**BANK_EDGE, "object_mention": "예시예금"}
        report = extract_knowledge(
            [PRODUCT], relation_shapes=load_relation_shapes(ONTOLOGY),
            client=FixtureClient([wrong_id, reversed_edge, invented_quote, wrong_mention]),
            model="fixture-model",
        )
        self.assertEqual(report["triples"], [])
        self.assertEqual(report["status"], "partial")
        self.assertEqual([row["reason"] for row in report["rejections"]],
                         ["unknown_relation", "unknown_relation", "quote_not_in_chunk", "object_mention_mismatch"])

    def test_cli_loads_chunks_filters_before_limit_and_writes_verified_result(self):
        from scripts import extract_knowledge_triples as cli

        with tempfile.TemporaryDirectory() as folder:
            input_file = Path(folder) / "chunks.jsonl"
            output_file = Path(folder) / "triples.json"
            input_file.write_text("\n".join(json.dumps(x) for x in (PRODUCT, POLICY)), encoding="utf-8")
            with patch.object(cli, "OpenAIJsonClient", return_value=FixtureClient([BENEFIT_EDGE])):
                status = cli.main([
                    "--chunks", str(input_file), "--output", str(output_file),
                    "--chunk-type", "policy_benefit", "--limit", "1", "--model", "fixture-model",
                ])
            self.assertEqual(status, 0)
            report = json.loads(output_file.read_text(encoding="utf-8"))
        (row,) = report["triples"]
        self.assertEqual(row["predicate"], "HAS_BENEFIT")
        self.assertEqual(row["object"], {"label": "Benefit", "id": "20260101000000000001:001"})
        self.assertEqual(row["evidence"][0]["object_mention"], "월 20만원")
        self.assertEqual(report["usage"]["llm_calls"], 1)

    def test_cli_failed_completion_preserves_existing_report(self):
        from scripts import extract_knowledge_triples as cli

        with tempfile.TemporaryDirectory() as folder:
            input_file = Path(folder) / "chunks.jsonl"
            output_file = Path(folder) / "triples.json"
            input_file.write_text(json.dumps(PRODUCT), encoding="utf-8")
            output_file.write_text('{"previous": true}', encoding="utf-8")
            with patch.object(cli, "OpenAIJsonClient", return_value=FixtureClient(
                RuntimeError("service unavailable"), RuntimeError("service unavailable"),
                RuntimeError("service unavailable"),
            )), patch.dict("os.environ", {"FINANCE_LLM_RETRY_BASE_SECONDS": "0", "FINANCE_LLM_MAX_ATTEMPTS": "3"}):
                status = cli.main(["--chunks", str(input_file), "--output", str(output_file)])
            self.assertEqual(status, 1)
            self.assertEqual(json.loads(output_file.read_text(encoding="utf-8")), {"previous": True})


if __name__ == "__main__":
    unittest.main()
