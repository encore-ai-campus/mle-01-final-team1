import unittest

from scripts.neo4j_verify_json_spo import Triple, inspect_records, parse_records, verify_triples


DEPOSIT_RATE = {
    "product_id": "deposit-1",
    "disclosure_month": "202610",
    "rate_type_code": "S",
    "term_months": 12,
    "base_rate": 3.6,
    "max_rate": 3.6,
    "rate_basis": {"base_rate": "base", "max_rate": "max"},
}


class JsonSpoTests(unittest.TestCase):
    def test_duplicate_json_object_keys_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            parse_records('{"records":[{"term_months":12,"term_months":24}]}')

    def test_required_optional_and_key_parent_checks(self):
        row = dict(DEPOSIT_RATE, product_id=" ", base_rate=None)
        result = inspect_records("deposit_rates", [row, DEPOSIT_RATE, DEPOSIT_RATE],
                                 parent_keys={("different", "202610")})
        self.assertFalse(result["passed"])
        self.assertEqual(result["issues"]["missing_required"], 2)
        self.assertEqual(result["issues"]["duplicate_key"], 1)
        self.assertEqual(result["issues"]["unmatched_disclosure"], 2)
        self.assertEqual(result["optional_missing"]["rate_type"], 3)

    def test_boolean_is_not_accepted_as_an_integer_or_rate(self):
        row = dict(DEPOSIT_RATE, term_months=True, max_rate=False)
        result = inspect_records("deposit_rates", [row], parent_keys={("deposit-1", "202610")})
        self.assertFalse(result["passed"])
        self.assertEqual(result["issues"]["invalid_type_or_format"], 2)

    def test_loan_average_null_is_recorded_as_an_allowed_missing_value(self):
        row = dict(DEPOSIT_RATE)
        row.update(repayment_type_code="D", min_rate=4.0, average_rate=None,
                   rate_basis={"min_rate": "range", "max_rate": "range", "average_rate": None})
        result = inspect_records("loan_rates", [row], parent_keys={("deposit-1", "202610")})
        self.assertTrue(result["passed"])
        self.assertEqual(result["optional_missing"]["average_rate"], 1)

    def test_missing_direction_and_ontology_entry_are_reported_separately(self):
        triple = Triple("FinancialProduct", "product-1", "SUPPORTED_BY", "Evidence", "evidence-1",
                        "deposit_products", "/records/0/join_method")
        checks = []

        def query(statement, params):
            checks.append(statement)
            self.assertEqual(params["source_locator"], "/records/0/join_method")
            return [[0]], {}

        results = verify_triples(query, [triple], {"FinancialProduct": "product_id", "Evidence": "evidence_id"}, set())
        self.assertIn("-[r:SUPPORTED_BY]->", checks[0])
        self.assertFalse(results["passed"])
        self.assertFalse(results["examples"][0]["declared_in_ontology"])
        self.assertEqual(results["examples"][0]["matches"], 0)


if __name__ == "__main__":
    unittest.main()
