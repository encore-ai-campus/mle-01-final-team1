from copy import deepcopy
import unittest

from scripts.neo4j_verify_reload import canonical_rows, compare_runs, parse_write_counters, validate_local_uri


class ReloadReproducibilityTests(unittest.TestCase):
    def test_only_explicit_ipv4_loopback_http_targets_are_allowed(self):
        validate_local_uri("http://127.0.0.1:17474")
        for uri in ("neo4j+s://example.databases.neo4j.io", "http://0.0.0.0:17474",
                    "http://127.0.0.1:17474/db", "http://127.0.0.1", "http://user@127.0.0.1:17474"):
            with self.subTest(uri=uri), self.assertRaises(ValueError):
                validate_local_uri(uri)

    def test_fingerprints_ignore_row_and_map_order_but_preserve_duplicates(self):
        rows = [["b", {"z": 1, "a": 2}], ["a", {"term": 12}]]
        reordered = [["a", {"term": 12}], ["b", {"a": 2, "z": 1}]]
        self.assertEqual(canonical_rows(rows), canonical_rows(reordered))
        self.assertNotEqual(canonical_rows(rows), canonical_rows(rows + rows[:1]))

    def test_loader_write_counters_must_be_present(self):
        self.assertEqual(parse_write_counters('target: local\nwrite counters: {"nodesCreated": 0, "relationshipsCreated": 0}'),
                         {"nodesCreated": 0, "relationshipsCreated": 0})
        with self.assertRaises(ValueError):
            parse_write_counters('write counters: {"nodesCreated": 0}')

    def test_matching_counts_do_not_hide_changed_node_properties(self):
        counts = {"nodes": {"FinancialProduct": 1}, "relationships": {"OFFERED_BY": 1}}
        first = {
            "write_counters": {"nodesCreated": 1, "relationshipsCreated": 1},
            "snapshot": {"counts": counts, "nodes": {"FinancialProduct": "first"},
                         "relationships": {"OFFERED_BY": "same"}, "queries": {"CQ-01": "same"}},
        }
        second = deepcopy(first)
        second["write_counters"] = {"nodesCreated": 0, "relationshipsCreated": 0}
        self.assertTrue(compare_runs(first, second, counts)["passed"])
        second["snapshot"]["nodes"]["FinancialProduct"] = "changed"
        self.assertFalse(compare_runs(first, second, counts)["passed"])


if __name__ == "__main__":
    unittest.main()
