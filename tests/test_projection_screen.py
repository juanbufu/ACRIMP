import unittest
from screening.projection import Projection, verify, FIELDS, LAYOUTS, pack, unpack


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{f: str(i * 7 + j) for j, f in enumerate(FIELDS)} for i in range(17)]

    def test_all_layouts_projections_and_updates(self):
        for layout in LAYOUTS:
            s = Projection(self.rows, layout)
            for fields in [('address', 'totalTokens'), FIELDS, ('volumeMultiplier',)]:
                targets = [0, 2, 16]
                blob = s.answer(targets, fields)
                got = verify(blob, s.top.root, s.top.version, layout, 17, targets, fields)
                self.assertEqual(got, {i: {f: self.rows[i][f] for f in fields} for i in targets})
            old = s.answer([2], FIELDS)
            old_root = s.top.root
            s.update({2: {'totalTokens': '999'}})
            with self.assertRaises(ValueError):
                verify(old, s.top.root, s.top.version, layout, 17, [2], FIELDS)
            new = s.answer([2], FIELDS)
            self.assertEqual(verify(new, s.top.root, s.top.version, layout, 17, [2], FIELDS)[2]['totalTokens'], '999')
            with self.assertRaises(ValueError):
                verify(new, old_root, 0, layout, 17, [2], FIELDS)

    def test_tampering_context_and_missing_groups(self):
        for layout in LAYOUTS:
            s = Projection(self.rows, layout)
            blob = s.answer([0, 2], FIELDS)
            bad = bytearray(blob)
            bad[-1] ^= 1
            for modified in [bytes(bad), blob + b'x', pack(unpack(blob)[:-1])]:
                with self.assertRaises((ValueError, UnicodeDecodeError)):
                    verify(modified, s.top.root, 0, layout, 17, [0, 2], FIELDS)
            with self.assertRaises(ValueError):
                verify(blob, b'0' * 32, 0, layout, 17, [0, 2], FIELDS)
            with self.assertRaises(ValueError):
                verify(blob, s.top.root, 0, layout, 18, [0, 2], FIELDS)
            with self.assertRaises(ValueError):
                verify(blob, s.top.root, 0, layout, 17, [0, 3], FIELDS)

    def test_group_roots_cannot_be_swapped_between_versions(self):
        s = Projection(self.rows, 'grouped')
        old = unpack(s.answer([2], FIELDS))
        s.update({2: {'totalTokens': '999'}})
        new = unpack(s.answer([2], FIELDS))
        new[1] = old[1]
        with self.assertRaises(ValueError):
            verify(pack(new), s.top.root, s.top.version, 'grouped', 17, [2], FIELDS)

    def test_unsorted_targets_and_reordered_projection(self):
        for layout in LAYOUTS:
            s = Projection(self.rows, layout)
            for targets in ([16, 0, 2], [2, 0, 16], [0, 16, 2]):
                for fields in [('totalTokens', 'address'), tuple(reversed(FIELDS))]:
                    got = verify(s.answer(targets, fields), s.top.root, 0, layout, 17, targets, fields)
                    self.assertEqual(list(got), targets)
                    self.assertEqual(got, {i: {f: self.rows[i][f] for f in fields} for i in targets})
