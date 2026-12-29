import unittest

from screening.binding_workloads import v2cache as v
from screening.daily_binding import auth
from screening.daily_binding import replay as r


class CachePort(unittest.TestCase):
    def setUp(self):
        self.keys = [bytes([s]) + bytes(19) for s in range(4)]
        self.mapping = {k: i + 1 for i, k in enumerate(self.keys)}
        self.state = auth.State(self.mapping)
        self.client = v.PageCache()
        self.server = r.NodeMemo(True)

    def read(self, keys):
        row = r.Row(
            12,
            0,
            0,
            "",
            "lookup",
            tuple(keys),
            (),
            tuple(self.mapping.get(k, 0) for k in keys),
        )
        return v.run(row, self.client, self.server, self.state)

    def update(self, i, val):
        self.state.update([(self.keys[i], val)])
        self.mapping[self.keys[i]] = val

    def test_shared_subtree_and_changed_page(self):
        self.assertEqual(self.read(self.keys[:2])["fetches"], 2)
        self.update(3, 12)
        checked = self.read(self.keys[:2])
        self.assertEqual(
            (checked["subtree_matches"], checked["fresh_skips"], checked["fetches"]),
            (1, 1, 0),
        )
        self.assertEqual(self.read(self.keys[:2])["fresh_skips"], 2)
        self.update(1, 99)
        checked = self.read(self.keys[:2])
        self.assertEqual((checked["stale_pages"], checked["fetches"]), (1, 1))

    def test_detects_tampered_sibling_and_page(self):
        original = self.state.page
        self.state.page = lambda s: auth.encode_page({self.keys[s]: 55})
        with self.assertRaisesRegex(ValueError, "invalid subtree proof"):
            self.read(self.keys[:1])
        self.state.page = original
        self.client = v.PageCache()
        self.server = r.NodeMemo(True)
        original_encode = self.server.encode

        def tamper(raw):
            return original_encode(bytes([raw[0] ^ 1]) + raw[1:])

        self.server.encode = tamper
        with self.assertRaisesRegex(ValueError, "invalid subtree proof"):
            self.read(self.keys[:1])
        self.assertIsNone(self.client.pages[0])
