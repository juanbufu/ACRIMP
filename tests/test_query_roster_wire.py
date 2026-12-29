import random
import unittest

from queryscreen.roster_wire import MODES, apply_patch, encode_patch


class RosterPatchTests(unittest.TestCase):
    def test_set_edits_and_invalid_patch(self):
        rng = random.Random(17)
        addresses = ['0x' + i.to_bytes(20, 'big').hex() for i in range(520)]
        for n, m in [(0, 0), (0, 4), (4, 0), (260, 260), (520, 519)]:
            old, new = set(rng.sample(addresses, n)), set(rng.sample(addresses, m))
            for mode in MODES:
                wire = encode_patch(old, new, mode)
                self.assertEqual(apply_patch(old, wire), new)
                for invalid in [wire[:-1], wire + b'\x99']:
                    with self.assertRaises(ValueError):
                        apply_patch(old, invalid)

    def test_invalid_tail_bits_or_ranks(self):
        old = {'0x' + '01'*20}
        for mode in ('bitmap', 'rank', 'fixed'):
            wire = encode_patch(old, set(), mode)
            with self.assertRaises(ValueError):
                apply_patch(old, wire[:-1] + b'\x02')
