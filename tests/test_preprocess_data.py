"""전처리의 출력 계약을 작은 원본 데이터로 검증한다."""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import preprocess_data  # noqa: E402


class PreprocessDataTests(unittest.TestCase):
    def test_run_writes_all_datasets_and_reports_source_anomalies(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "schema").mkdir()
            (project / "data" / "raw").mkdir(parents=True)
            for name in ("field_mapping.csv", "missing_value_policy.csv"):
                shutil.copyfile(ROOT / "schema" / name, project / "schema" / name)

            sources = {
                "청년정책.json": {"policies": [{
                    "plcyNo": "policy-1", "plcyNm": "청년 지원", "plcySprtCn": "월세 지원",
                    "sprtTrgtMaxAge": "999", "aplyYmd": "20261102 ~ 20261211",
                    "earnMinAmt": "확인 필요",
                }]},
                "적금.json": {"products": [{
                    "product_id": "saving-1",
                    "base": {"fin_prdt_nm": "청년 적금", "etc_note": "최소 가입 금액 2만원"},
                    "rate_options": [{"data": {"intr_rate": "3.50", "save_trm": "12"}}],
                }]},
                "정기예금.json": {"products": []},
                "전체자금 대출.json": {"products": [{
                    "product_id": "loan-1", "base": {"fin_prdt_nm": "전세 대출"},
                    "rate_options": [{"data": {
                        "lend_rate_min": "4.0", "lend_rate_avg": "3.5", "lend_rate_max": "5.0",
                    }}],
                }]},
            }
            for name, payload in sources.items():
                (project / "data" / "raw" / name).write_text(
                    json.dumps(payload, ensure_ascii=False), encoding="utf-8"
                )

            report = preprocess_data.run(project, "data/processed")
            output = project / "data" / "processed"
            self.assertEqual(
                {path.name for path in output.glob("*.json")},
                {
                    "youth_policy.json", "savings_products.json", "savings_rates.json",
                    "deposit_products.json", "deposit_rates.json", "loan_products.json",
                    "loan_rates.json", "data_quality_report.json",
                },
            )

            policy = json.loads((output / "youth_policy.json").read_text())["records"][0]
            self.assertEqual(policy["application_start_date"], "2026-11-02")
            self.assertEqual(policy["application_end_date"], "2026-12-11")
            self.assertIsNone(policy["max_age"])
            self.assertTrue(policy["age_unlimited"])
            self.assertEqual(policy["min_income_raw"], "확인 필요")
            self.assertEqual(report["datasets"]["youth_policy"]["conversion_issue_count"], 1)

            saving = json.loads((output / "savings_products.json").read_text())["records"][0]
            rate = json.loads((output / "savings_rates.json").read_text())["records"][0]
            self.assertNotIn("product_type", saving)
            self.assertEqual(saving["min_subscription_amount_krw"], 20_000)
            self.assertEqual(rate["base_rate"], 3.5)
            self.assertEqual(rate["term_months"], 12)
            self.assertEqual(rate["product_id"], "saving-1")

            self.assertEqual(report["datasets"]["loan"]["rate_range_violation_count"], 1)
            loan_rate = json.loads((output / "loan_rates.json").read_text())["records"][0]
            self.assertEqual(loan_rate["average_rate"], 3.5)
            self.assertEqual(
                report["datasets"]["loan"]["rate_range_violations"][0]["violation_types"],
                ["average_below_min"],
            )
            self.assertEqual(
                json.loads((output / "data_quality_report.json").read_text()), report
            )

    def test_missing_value_policy_preserves_unknown_instead_of_guessing(self):
        mapping = {("savings", "products[].base", "max_limit"): ("max_limit", "numeric")}
        missing_policy = {("savings", "max_limit"): ("unknown", None)}
        record, issues = preprocess_data.normalize_record(
            {"max_limit": " "}, mapping, "savings", "products[].base", missing_policy
        )
        self.assertIsNone(record["max_limit"])
        self.assertEqual(record["max_limit_status"], "unknown")
        self.assertEqual(issues, [])
        supplied, issues = preprocess_data.normalize_record(
            {"max_limit": "500,000"}, mapping, "savings", "products[].base", missing_policy
        )
        self.assertEqual(supplied["max_limit"], 500_000)
        self.assertEqual(supplied["max_limit_status"], "present")
        self.assertEqual(issues, [])

    def test_open_application_period_does_not_invent_an_end_date(self):
        dates = preprocess_data.parse_application_period("2026.11.02부터 예산 소진 시까지")
        self.assertEqual(dates["application_start_date"], "2026-11-02")
        self.assertIsNone(dates["application_end_date"])

    def test_duplicate_policy_ids_are_reported(self):
        mapping = {("youth_policy", "policies", "plcyNo"): ("policy_id", "string")}
        _, quality = preprocess_data.process_policy(
            {"policies": [{"plcyNo": "P-1"}, {"plcyNo": "P-1"}]}, mapping
        )
        self.assertEqual(quality["duplicate_id_count"], 1)


if __name__ == "__main__":
    unittest.main()
