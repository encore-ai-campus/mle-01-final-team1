"""A live policy score needs a content fingerprint from the database."""
import unittest

from agent_test.common import catalog
from agent_test.common.search_eval import snapshot_is_verified


class PolicySnapshotTests(unittest.TestCase):
    def test_policy_digest_ignores_graph_collection_order(self):
        rows = [
            {'id': 'B', 'name': 'B', 'regions': ['44', '11'], 'benefits': [{'id': '2'}, {'id': '1'}]},
            {'id': 'A', 'name': 'A', 'regions': ['11'], 'benefits': []},
        ]
        reversed_rows = [
            {'id': 'A', 'name': 'A', 'regions': ['11'], 'benefits': []},
            {'id': 'B', 'name': 'B', 'regions': ['11', '44'], 'benefits': [{'id': '1'}, {'id': '2'}]},
        ]
        baseline = catalog.catalog_digest('policy', rows)
        self.assertEqual(baseline, catalog.catalog_digest('policy', reversed_rows))
        changed = [dict(row) for row in rows]
        changed[0] = {**changed[0], 'name': 'Changed'}
        self.assertNotEqual(baseline, catalog.catalog_digest('policy', changed))

    def test_live_verification_requires_real_matching_digest(self):
        digest = 'a' * 64
        self.assertTrue(snapshot_is_verified({'data_version': digest}, digest))
        self.assertFalse(snapshot_is_verified({'data_version': digest}, 'b' * 64))
        self.assertFalse(snapshot_is_verified({'data_version': '202610'}, '202610'))
        self.assertFalse(snapshot_is_verified({'data_version': digest}, None))

    def test_policy_snapshot_includes_processed_json(self):
        graph = [{'id': 'A', 'name': 'A', 'regions': [], 'benefits': []}]
        original = {'records': [{'policy_id': 'A', 'job_code': ['employed']}]}
        changed = {'records': [{'policy_id': 'A', 'job_code': ['job_seeking']}]}
        self.assertNotEqual(catalog.policy_snapshot_digest(graph, original),
                            catalog.policy_snapshot_digest(graph, changed))


if __name__ == '__main__':
    unittest.main()
