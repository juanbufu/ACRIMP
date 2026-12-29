import itertools
import unittest
from unittest.mock import patch

from acrimp.core import required_positions
from acrimp.policies import select_cache


class PolicyTests(unittest.TestCase):
    def select(self, method, current=None, history=None, **kwargs):
        return select_cache(method, 8, 4, {7, 8, 11, 12} if current is None else current,
                            set(range(2, 16)), self.history if history is None else history,
                            list(range(2, 16)), **kwargs)

    @property
    def history(self):
        return [[6, 7]] * 2 + [[1, 3, 4]] * 3 + [[1, 2, 5]] * 4

    def cost(self, cache):
        return sum(len(required_positions(8, batch, cache)) for batch in self.history)

    def test_toy_one_exchange_trap_and_joint_escape(self):
        initial, trap, joint = {7, 8, 11, 12}, {7, 9, 11, 12}, {7, 9, 10, 13}
        self.assertEqual([self.cost(c) for c in (initial, trap, joint)], [6, 4, 3])
        for removed in trap:
            for admitted in set(range(2, 16)) - trap:
                self.assertGreaterEqual(self.cost(trap - {removed} | {admitted}), 6)
        # Twenty half-pool slots include all four residents and ten outsiders.
        greedy, gs = self.select('greedy', pool_size=20)
        two, ts = self.select('two_swap', pool_size=20)
        selected, js = self.select('joint', pool_size=20)
        self.assertEqual(self.cost(greedy), 4)
        self.assertEqual(self.cost(two), 3)
        self.assertEqual(self.cost(selected), 3)
        self.assertEqual(two, selected)
        self.assertEqual(gs['candidate_pool'], ts['candidate_pool'])
        self.assertEqual(ts['candidate_pool'], js['candidate_pool'])
        self.assertFalse(js['global_optimality_claimed'])

    def test_shared_pool_frozen_positions_and_exact_local_optimum(self):
        outputs = [self.select(method) for method in ('greedy', 'two_swap', 'joint')]
        pools = [stats['candidate_pool'] for _, stats in outputs]
        self.assertEqual(pools[0], pools[1])
        self.assertEqual(pools[1], pools[2])
        self.assertLessEqual(len(pools[0]), 10)
        selected, stats = outputs[-1]
        pool, frozen = set(stats['candidate_pool']), set(stats['frozen'])
        self.assertTrue(all(frozen <= result for result, _ in outputs))
        original = {7, 8, 11, 12}
        key = lambda c: (self.cost(c), len(c - original), tuple(sorted(c)))
        candidates = (frozen | set(s) for k in range(5 - len(frozen))
                      for s in itertools.combinations(pool, k))
        self.assertEqual(selected, min(candidates, key=key))
        self.assertLessEqual(stats['evaluated_sets'], 2 ** len(pool))
        self.assertGreaterEqual(stats['score_requests'], stats['evaluated_sets'])
        self.assertEqual(stats['score_bytes'], self.cost(selected) * 36)

    def test_fill_and_no_future_or_value_inputs(self):
        for method in ('lru', 'greedy', 'two_swap', 'joint'):
            selected, stats = self.select(method, current=set(), history=[], pool_size=0)
            self.assertEqual(len(selected), 4 if method == 'lru' else 0)
            self.assertTrue(selected <= set(range(2, 16)))
            self.assertNotIn(1, selected)
            self.assertEqual(len(stats['initial_cache']), 0 if method == 'lru' else 4)
        selected, _ = select_cache('lru', 8, 2, set(), {2, 3, 4}, [], [2, 4, 3, 2])
        self.assertEqual(selected, {2, 3})

    def test_lru_does_not_score_historical_proofs(self):
        with patch('acrimp.policies.required_positions', side_effect=AssertionError('LRU scored')):
            selected, stats = self.select('lru')
        self.assertEqual(selected, {12, 13, 14, 15})
        self.assertEqual(stats['evaluated_sets'], 0)
        self.assertEqual(stats['score_requests'], 0)
        self.assertIsNone(stats['initial_score_bytes'])
        self.assertIsNone(stats['score_bytes'])

    def test_original_cache_competes_with_forced_fill(self):
        for method in ('greedy', 'two_swap', 'joint'):
            with self.subTest(method=method):
                selected, stats = select_cache(method, 4, 3, {4}, {2, 4, 5}, [[0]], [4], 2)
                self.assertEqual(selected, {4})
                self.assertEqual(stats['score_bytes'], 0)
                self.assertEqual(stats['admitted'], 0)
                self.assertEqual(stats['initial_cache'], [2, 4, 5])

    def test_determinism_and_no_mutation(self):
        current, available, history, order = {7, 8, 11, 12}, set(range(2, 16)), self.history, [2, 3]
        before = current.copy(), available.copy(), [b[:] for b in history], order[:]
        args = ('joint', 8, 4, current, available, history, order)
        self.assertEqual(select_cache(*args), select_cache(*args))
        self.assertEqual((current, available, history, order), before)

    def test_capacity_zero_and_invalid_inputs(self):
        selected, _ = select_cache('joint', 8, 0, set(), {2, 3}, [[0]], [], 10)
        self.assertEqual(selected, set())
        with self.assertRaises(ValueError):
            select_cache('joint', 8, 4, set(), {1, 2}, [], [])
        with self.assertRaises(ValueError):
            self.select('unknown')
        with self.assertRaises(ValueError):
            self.select('joint', history=[[8]])


if __name__ == '__main__':
    unittest.main()
