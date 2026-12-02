import unittest

from scripts.neo4j_query_performance import measure, summarize_profile


class QueryPerformanceTests(unittest.TestCase):
    def test_profile_totals_include_every_operator(self):
        plan = {
            "operatorType": "ProduceResults", "dbHits": 0,
            "children": [{
                "operatorType": "Expand", "dbHits": 7,
                "children": [{"operatorType": "NodeUniqueIndexSeek", "dbHits": 2}],
            }],
        }
        hits, operators = summarize_profile(plan)
        self.assertEqual(hits, 9)
        self.assertEqual([operator["db_hits"] for operator in operators], [0, 7, 2])

    def test_missing_db_hits_do_not_look_like_zero(self):
        plan = {
            "operatorType": "Projection@private-database", "dbHits": 7,
            "children": [{"operatorType": "ProcedureCall@private-database"}],
        }

        def run(statement, parameters):
            return [[1]], 1, 0, 0, plan

        metrics = measure(run, "RETURN 1", {}, bool, repeats=1, warmups=0)["profile"]
        self.assertIsNone(metrics["db_hits"])
        self.assertEqual(metrics["reported_db_hits"], 7)
        self.assertIsNone(metrics["operators"][1]["db_hits"])
        self.assertEqual(metrics["operators"][1]["operator"], "ProcedureCall")

    def test_warmups_are_excluded_and_profile_is_separate(self):
        durations = iter([900, 1, 4, 2, 3, 50])
        calls = []
        profile = {"operatorType": "ProduceResults", "dbHits": 3}

        def run(statement, parameters):
            calls.append(statement)
            return [["expected"]], next(durations), 1, 2, profile

        report = measure(run, "RETURN $target", {"target": "expected"},
                         lambda rows: ["expected"] in rows, repeats=4, warmups=1)
        self.assertEqual(calls, ["RETURN $target"] * 5 + ["PROFILE RETURN $target"])
        self.assertEqual(report["query"]["samples_ms"], [1, 4, 2, 3])
        self.assertEqual(report["query"]["median_ms"], 2.5)
        self.assertEqual(report["query"]["p95_ms"], 4)
        self.assertEqual(report["profile"]["client_ms"], 50)
        self.assertEqual(report["profile"]["db_hits"], 3)

    def test_rejects_a_profile_that_does_not_return_expected_data(self):
        def run(statement, parameters):
            rows = [] if statement.startswith("PROFILE ") else [["expected"]]
            return rows, 1, 0, 0, {"operatorType": "ProduceResults", "dbHits": 0}

        with self.assertRaisesRegex(ValueError, "PROFILE"):
            measure(run, "RETURN 1", {}, bool, repeats=1, warmups=0)


if __name__ == "__main__":
    unittest.main()
