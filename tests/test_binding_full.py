import unittest

from screening.binding_workloads.full_directory import Mirror, reply
from screening.daily_binding import auth, replay


class FullDirectoryTest(unittest.TestCase):
    def test_signed_snapshot_and_incomplete_delta(self):
        old = bytes.fromhex('11' * 20)
        new = bytes.fromhex('a2' * 20)
        state = auth.State({old: 42})
        mirror = Mirror()
        v0 = replay.POS.pack(1, 0, 0)
        v1 = replay.POS.pack(2, 0, 0)
        first = reply(state, b'F' + v0, b'', {})
        damaged = bytearray(first)
        damaged[15] ^= 1
        with self.assertRaises(ValueError):
            mirror.accept(v0, bytes(damaged))
        mirror.accept(v0, first)
        state.update([(old, 0), (new, 42)])
        request = b'D' + v1 + v0
        with self.assertRaises(ValueError):
            mirror.accept(v1, reply(state, request, v0, {new: 42}))
        self.assertEqual(mirror.previous, v0)
        self.assertEqual(auth.lookup_page(mirror.pages[old[0]], [old]), {old: 42})
        mirror.accept(v1, reply(state, request, v0, {old: 0, new: 42}))
        self.assertEqual(auth.lookup_page(mirror.pages[old[0]], [old]), {old: 0})
        self.assertEqual(auth.lookup_page(mirror.pages[new[0]], [new]), {new: 42})
        with self.assertRaises(ValueError):
            mirror.accept(v1, first)
