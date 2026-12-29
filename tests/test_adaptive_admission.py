import random
import unittest
from collections import Counter

from screening.binding_workloads.adaptive_admission import Adaptive, Changing, GroupRent
from screening.daily_binding import replay


class AdmissionTest(unittest.TestCase):
    def test_revisit_within_residence_and_cold_scan(self):
        c = Adaptive("distance-cost", 0)
        keys = [bytes([0]) + i.to_bytes(19, "big") for i in range(16)]
        c.t = 1
        self.assertEqual(c.mode(0, keys), b"P")
        c.t += 1
        self.assertEqual(c.mode(0, keys), b"F")
        # Confirm why a retained point answer changes the choice on the same accesses.
        for k in keys:
            c.remember(k, 1, bytes(32), bytes(32))
        c.t += 1
        self.assertEqual(c.mode(0, keys), b"P")
        for p in range(1, 256):
            c.t += 1
            self.assertEqual(c.mode(p, [bytes([p]) + bytes(19)]), b"P")
        self.assertEqual(len(set(c.last)), 256)
        self.assertLessEqual(c.size, replay.LIMIT)

    def test_cohort_cost_observes_missing_answers(self):
        a = GroupRent("group-economic", 0)
        null = GroupRent("group-horizon", 0)
        first = [bytes([p]) + i.to_bytes(19, "big") for p in (0, 1) for i in range(6)]
        for c in (a, null):
            c.inspect(first)
            c.t += 1
            self.assertFalse(c.repeated)
            self.assertEqual(c.mode(0, first[:6]), b"P")
            c.inspect(first[::-1])
            c.t += 1
            self.assertTrue(c.repeated)
        self.assertEqual(a.mode(0, first[:6]), b"F")
        self.assertEqual(null.mode(0, first[:6]), b"P")
        for k in first[:6]:
            a.remember(k, 5, bytes(32), bytes(32))
        self.assertEqual(a.mode(0, first[:6]), b"P")
        a.inspect(first[:6])
        a.inspect(first[:6])
        self.assertFalse(a.repeated)

    def test_only_density_and_prefix_pool_change(self):
        s = object.__new__(Changing)
        s.hot = list(range(16))
        s.rng = random.Random(77)
        groups = [s.prefix_counts(32, 8, False, i) for i in range(128)]
        self.assertEqual({sum(g.values()) for g in groups}, {32})
        self.assertEqual(Counter(len(g) for g in groups), {2: 64, 8: 64})
        self.assertEqual({p for g in groups[:32] for p in g}, set(range(8)))
        self.assertGreater(len({p for g in groups[32:64] for p in g}), 8)
