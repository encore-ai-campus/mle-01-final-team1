import unittest

from scripts.neo4j_ingest import KEYS
from scripts.neo4j_verify_full import graph_integrity_checks


class GraphIntegrityTests(unittest.TestCase):
    def test_expected_direction_and_unique_identifiers_pass(self):
        replies = iter([
            [],
            [["FinancialProduct", 0, 0, 0], ["Evidence", 0, 0, 0]],
            [[["FinancialProduct"], "SUPPORTED_BY", ["Evidence"], 3, 0]],
        ])

        def query(statement, **params):
            return next(replies)

        checks = graph_integrity_checks(query, KEYS)
        self.assertTrue(all(check["passed"] for check in checks.values()))
        self.assertEqual(checks["relationship_integrity"]["relationships_checked"], 3)

    def test_reports_isolates_including_unlabeled_nodes(self):
        replies = iter([[[["Institution"], 2], [[], 1]], [], []])

        def query(statement, **params):
            return next(replies)

        check = graph_integrity_checks(query, KEYS)["isolated_nodes"]
        self.assertFalse(check["passed"])
        self.assertEqual(check["count"], 3)
        self.assertIn({"labels": [], "count": 1}, check["by_labels"])

    def test_reports_missing_invalid_and_duplicate_identifiers(self):
        replies = iter([[], [["FinancialProduct", 2, 1, 3], ["Evidence", 1, 0, 0]], []])

        def query(statement, **params):
            if "identity_keys" in params:
                self.assertEqual(params["identity_keys"]["Evidence"], "evidence_id")
            return next(replies)

        check = graph_integrity_checks(query, KEYS)["node_identifiers"]
        self.assertFalse(check["passed"])
        self.assertEqual((check["missing"], check["invalid_type"], check["duplicate"]), (3, 1, 3))

    def test_reports_reverse_wrong_type_and_parallel_relationships(self):
        replies = iter([[], [], [
            [["FinancialProduct"], "SUPPORTED_BY", ["Evidence"], 3, 2],
            [["Evidence"], "SUPPORTED_BY", ["FinancialProduct"], 1, 0],
            [["FinancialProduct"], "HAS_BENEFIT", ["Evidence"], 1, 0],
        ]])

        def query(statement, **params):
            return next(replies)

        check = graph_integrity_checks(query, KEYS)["relationship_integrity"]
        self.assertFalse(check["passed"])
        self.assertEqual(check["relationships_checked"], 5)
        self.assertEqual(check["invalid_pattern_count"], 2)
        self.assertEqual(check["duplicate_count"], 2)
        self.assertEqual(sum(not row["allowed"] for row in check["by_pattern"]), 2)


if __name__ == "__main__":
    unittest.main()
