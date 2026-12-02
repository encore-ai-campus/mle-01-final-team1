import unittest

from scripts.neo4j_verify_vector_index import SEED_POLICY_IDS, TOP_K, verify


MODEL = "text-embedding-3-small"
INDEX = "youth_policy_semantic_embedding"
DIMENSIONS = 1536


class FakeReadAPI:
    def __init__(self, *, state="ONLINE", similarity="COSINE", missing_embedding=False, omit_seed=False):
        self.state = state
        self.similarity = similarity
        self.missing_embedding = missing_embedding
        self.omit_seed = omit_seed
        self.search_calls = 0

    def query(self, statement, parameters=None):
        if "SHOW VECTOR INDEXES" in statement:
            return [[INDEX, self.state, 100.0, "NODE", ["YouthPolicy"], ["semantic_embedding"],
                     "vector-2.0", {"indexConfig": {"vector.dimensions": DIMENSIONS,
                                                    "vector.similarity_function": self.similarity}}]], {}
        if "db.index.vector.queryNodes" in statement:
            self.search_calls += 1
            neighbors = [[f"other-{index}", 0.9] for index in range(TOP_K - 1)]
            nearest = "another" if self.omit_seed else parameters["policy_id"]
            return [[nearest, 1.0], *neighbors], {}
        rows = [[policy_id, MODEL, DIMENSIONS, True] for policy_id in SEED_POLICY_IDS]
        if self.missing_embedding:
            rows[0][1:] = [None, None, False]
        return rows, {}


class VectorIndexTests(unittest.TestCase):
    def check(self, api):
        return verify(api, set(SEED_POLICY_IDS), index_name=INDEX, model=MODEL, dimensions=DIMENSIONS)

    def test_captures_actual_index_options_coverage_and_retrieval(self):
        report = self.check(FakeReadAPI())
        self.assertTrue(report["passed"])
        self.assertEqual(report["index"]["observed"]["index_provider"], "vector-2.0")
        self.assertEqual(report["policy_embeddings"]["matching_nonzero_vectors"], len(SEED_POLICY_IDS))
        self.assertTrue(all(run["seed_rank"] == 1 for run in report["search"]["runs"]))

    def test_wrong_configuration_or_unready_index_skips_search(self):
        for overrides in ({"state": "POPULATING"}, {"similarity": "EUCLIDEAN"}):
            with self.subTest(overrides=overrides):
                api = FakeReadAPI(**overrides)
                report = self.check(api)
                self.assertFalse(report["passed"])
                self.assertFalse(report["index"]["passed"])
                self.assertEqual(api.search_calls, 0)

    def test_present_policy_without_embedding_fails_coverage(self):
        report = self.check(FakeReadAPI(missing_embedding=True))
        self.assertFalse(report["passed"])
        self.assertEqual(report["policy_embeddings"]["missing_policy_ids"], 0)
        self.assertEqual(report["policy_embeddings"]["with_embedding"], len(SEED_POLICY_IDS) - 1)

    def test_top_k_without_the_seed_fails_search(self):
        report = self.check(FakeReadAPI(omit_seed=True))
        self.assertFalse(report["passed"])
        self.assertTrue(report["index"]["passed"])
        self.assertTrue(all(run["seed_rank"] is None for run in report["search"]["runs"]))


if __name__ == "__main__":
    unittest.main()
