import unittest
from unittest.mock import patch
from screening.binding_workloads import omit, policies
from screening.daily_binding import auth, replay


class LocalCoverage(unittest.TestCase):
    def setUp(self):
        self.keys = [bytes([1]) + i.to_bytes(19, "big") for i in range(1, 5)]
        self.state = auth.State({self.keys[0]: 7, self.keys[2]: 9})
        self.client = policies.make_client("points", 65535)
        self.memo = replay.NodeMemo(True)
        self.history = {}

    def query(self, i, keys, expected):
        row = replay.Row(i, 0, 0, "", "lookup", tuple(keys), (), tuple(expected))
        return omit.execute(row, self.client, self.memo, self.state, self.history)

    def test_negative_hit_and_rebinding(self):
        a, b, c, _ = self.keys
        self.query(1, [a, b], [7, 0])
        partially = self.query(2, [a, b, c], [7, 0, 9])
        self.assertEqual((partially["reused_keys"], partially["retries"]), (2, 0))
        self.state.update([(a, 0), (b, 7)])
        after = self.query(3, [a, b, c], [0, 7, 9])
        self.assertEqual(after["retries"], 1)
        self.assertEqual(self.query(4, [b], [7])["retries"], 0)

    def test_stale_response_is_rejected(self):
        a, b, _, _ = self.keys
        self.query(1, [a, b], [7, 0])
        self.state.update([(a, 0), (b, 7)])
        stale_state = auth.State({a: 7, self.keys[2]: 9})
        original = replay.response

        def stale(mode, s, keys, state, history, old, memo):
            return original(mode, s, keys, stale_state, history, old, memo)

        with patch.object(replay, "response", side_effect=stale):
            with self.assertRaisesRegex(ValueError, "(shard|commitment|root|proof)"):
                self.query(2, [a, b], [0, 7])

    def test_only_page_then_checked_patch(self):
        self.client = policies.make_client("incremental", 1)
        a, b, _, _ = self.keys
        first = self.query(1, [a, b], [7, 0])
        self.assertEqual(first["pages"], 1)
        old = self.state.shard_root(1)
        self.history[1, old] = self.state.page(1)
        self.state.update([(a, 0), (b, 7)])
        new = self.query(2, [a, b], [0, 7])
        self.assertEqual((new["retries"], new["patches"]), (1, 1))
