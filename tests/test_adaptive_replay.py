import itertools
import unittest

from queryscreen.adaptive_replay import oracle_plan


class OfflinePlanTests(unittest.TestCase):
    def test_retains_cache_across_boundary_and_can_prepay_directory(self):
        methods = ('boundary', 'p16', 'p24')
        costs = [[3, 9, 1, 7, 2], [1, 15, 4, 8, 9], [12, 18, 2, 9, 7], [10, 9, 2, 7, 3]]
        keys = [('boundary', False), ('p16', False), ('p16', True), ('p24', False), ('p24', True)]
        sequence = [{k: {'total_bytes': v} for k, v in zip(keys, values)} for values in costs]

        def independent_cost(actions):
            state = None
            total = 0
            for cell, action in zip(sequence, actions):
                total += cell[action, state == action]['total_bytes']
                if action != 'boundary':
                    state = action
            return total

        optimum, plan = oracle_plan(sequence, methods)
        self.assertEqual(optimum, min(independent_cost(a) for a in itertools.product(methods, repeat=4)))
        self.assertEqual(plan, ('p16', 'boundary', 'p16', 'p16'))
        self.assertEqual(optimum, 14)
