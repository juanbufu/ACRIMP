import unittest

from queryscreen.adaptive_rule import choose, scores


class AdaptiveChoiceTest(unittest.TestCase):
    def test_cache_binds_only_to_supplied_source_inventory(self):
        cold = scores(74275, 1000)
        warm = scores(74275, 1000, cached={'p24'})
        self.assertLess(warm['p24'], cold['p24'])
        self.assertEqual({k for k in cold if warm[k] != cold[k]}, {'p24'})

    def test_sparse_roster_and_explicit_cadence(self):
        self.assertEqual(choose(74275, 0), 'boundary')
        self.assertEqual(choose(74275, 1), 'boundary')
        cost = scores(74275, 1000, expected_uses=4)
        self.assertEqual(cost['boundary'], scores(74275, 1000)['boundary'])
        self.assertLess(cost['p24'], scores(74275, 1000)['p24'])
        self.assertEqual(choose(74275, 20000, methods=['p24']), 'p24')
