import unittest

from scripts.neo4j_verify_cq import assess


def evidence(field, value, locator=None):
    return {
        "source_file": "data/processed/deposit_products.json",
        "source_locator": locator or f"/records/0/{field}",
        "source_field": field,
        "supports_property": field,
        "source_value": value,
    }


class CompetencyQuestionTests(unittest.TestCase):
    def test_join_channels_evidence_is_compared_as_a_list(self):
        fields = ["인터넷", "스마트폰"]
        answer = {"join_method": fields}
        expected = [[answer, [evidence("join_method", fields)]]]
        actual = [[answer, [evidence("join_method", '["인터넷", "스마트폰"]')]]]
        result = assess(expected, actual)
        self.assertTrue(result["answers_match"])
        self.assertTrue(result["evidence"]["passed"])
        self.assertEqual(result["evidence"]["matched"], 1)

    def test_same_value_from_another_source_row_does_not_trace(self):
        answer = {"min_subscription_amount_krw": 10000}
        expected = [[answer, [evidence("min_subscription_amount_krw", 10000)]]]
        actual = [[answer, [evidence("min_subscription_amount_krw", 10000, "/records/1/min_subscription_amount_krw")]]]
        result = assess(expected, actual)
        self.assertTrue(result["answers_match"])
        self.assertFalse(result["evidence"]["passed"])
        self.assertEqual(result["evidence"]["matched"], 0)

    def test_duplicate_evidence_does_not_pass(self):
        item = evidence("base_rate", 3.6)
        answer = {"base_rate": 3.6}
        result = assess([[answer, [item]]], [[answer, [item, item]]])
        self.assertFalse(result["evidence"]["passed"])
        self.assertEqual(result["evidence"]["observed"], 2)

    def test_different_answer_and_missing_evidence_both_fail(self):
        expected = [[{"base_rate": 3.6}, [evidence("base_rate", 3.6)]]]
        actual = [[{"base_rate": 3.5}, []]]
        result = assess(expected, actual)
        self.assertFalse(result["answers_match"])
        self.assertFalse(result["evidence"]["passed"])

    def test_different_evidence_value_fails_even_with_correct_answer(self):
        answer = {"base_rate": 3.6}
        result = assess([[answer, [evidence("base_rate", 3.6)]]],
                        [[answer, [evidence("base_rate", 3.5)]]])
        self.assertTrue(result["answers_match"])
        self.assertFalse(result["evidence"]["passed"])

    def test_missing_answer_does_not_affect_other_rows_trace_count(self):
        expected = [[{"base_rate": 2.5}, [evidence("base_rate", 2.5)]],
                    [{"base_rate": 3.6}, [evidence("base_rate", 3.6)]]]
        result = assess(expected, expected[1:])
        self.assertFalse(result["answers_match"])
        self.assertEqual(result["evidence"]["matched"], 1)

    def test_integral_rate_from_neo4j_matches_the_same_json_number(self):
        expected = [[{"base_rate": 1}, [evidence("base_rate", 1)]]]
        actual = [[{"base_rate": 1.0}, [evidence("base_rate", 1.0)]]]
        result = assess(expected, actual)
        self.assertTrue(result["answers_match"])
        self.assertTrue(result["evidence"]["passed"])


if __name__ == "__main__":
    unittest.main()
