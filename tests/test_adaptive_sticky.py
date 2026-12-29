import unittest

from queryscreen.adaptive_sticky import choose_sticky


class StickyTest(unittest.TestCase):
    def test_one_purchase_over_sparse_dense_empty_dense_trace(self):
        slot = None
        methods = []
        purchases = 0
        for q in (1, 32805, 0, 32805):
            method = choose_sticky(74275, q, slot)
            methods.append(method)
            if method == 'p24' and slot is None:
                purchases += 1
                slot = 'p24'
        self.assertEqual(methods, ['boundary', 'p24', 'boundary', 'p24'])
        self.assertEqual(purchases, 1)

    def test_inventory_belongs_to_this_source(self):
        self.assertEqual(choose_sticky(74275, 8, set()), 'boundary')
        self.assertEqual(choose_sticky(74275, 8, {'p24'}), 'p24')
