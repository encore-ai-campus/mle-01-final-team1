"""A product Live score uses the same graph and processed files as its gold."""
import unittest

from agent_test.common import catalog


class ProductSnapshotTests(unittest.TestCase):
    def test_product_digest_ignores_rate_collection_order(self):
        one = [{'id': 'P', 'disclosure': {'disclosure_id': 'D'},
                'rate_options': [{'rate_option_id': 'R2'}, {'rate_option_id': 'R1'}]}]
        two = [{'id': 'P', 'disclosure': {'disclosure_id': 'D'},
                'rate_options': [{'rate_option_id': 'R1'}, {'rate_option_id': 'R2'}]}]
        self.assertEqual(catalog.catalog_digest('product', one), catalog.catalog_digest('product', two))
        two[0]['rate_options'][0]['base_rate'] = 5.1
        self.assertNotEqual(catalog.catalog_digest('product', one), catalog.catalog_digest('product', two))

    def test_product_snapshot_includes_processed_rates(self):
        graph = [{'id': 'P', 'disclosure': {'disclosure_id': 'D'}, 'rate_options': []}]
        before = {'savings_rates.json': {'records': [{'rate_option_id': 'R', 'base_rate': 5.0}]}}
        after = {'savings_rates.json': {'records': [{'rate_option_id': 'R', 'base_rate': 5.1}]}}
        self.assertNotEqual(catalog.product_snapshot_digest(graph, before),
                            catalog.product_snapshot_digest(graph, after))


if __name__ == '__main__':
    unittest.main()
