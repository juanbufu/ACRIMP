import unittest

from screening.binding_workloads import kim_ancestor as kim
from screening.binding_workloads import page4k_index as ix
from screening.binding_workloads.adaptive_directory import current
from screening.daily_binding import replay as r


class KimTests(unittest.TestCase):
    def test_sequential_fixed_root_witness_slots(self):
        # Fixed root and ordered leaves: sibling digests from read 0 let
        # read 1 stop at 257 and read 2 stop at 129. Calculated node 128
        # must never become a trusted ancestor. Upper directory only.
        for arm in kim.ARMS:
            state, s, c = ix.Index({}), kim.Memo(arm), kim.Memo(arm)
            for leaf, anchor, wire_len in (
                (256, 1, 257),
                (257, 257, 1),
                (258, 129, 33),
                (259, 259, 1),
            ):
                known = {leaf: current(state, leaf)}
                self.assertEqual(c.plan(known, state.root)[1], {anchor})
                wire = s.make_wire(state, known)
                self.assertEqual(len(wire), wire_len)
                c.check_wire(wire, known, state.root)
                self.assertIsNone(c.lookup(128))
            self.assertIsNone(c.lookup(257))  # 259 overwrote the unique depth-8 slot
            self.assertEqual(c.plan({257: current(state, 257)}, state.root)[1], {1})

    def test_changed_commitment_cannot_reuse_old_anchor(self):
        for arm in kim.ARMS:
            state = ix.Index({})
            s, c = kim.Memo(arm), kim.Memo(arm)
            known = {256: state.shard_root(0)}
            c.check_wire(s.make_wire(state, known), known, state.root)
            old = {257: state.shard_root(1)}
            self.assertEqual(c.plan(old, state.root)[1], {257})
            state.update([(bytes([1]) + bytes(19), 123)])
            self.assertEqual(c.plan(old, state.root)[1], {1})
            with self.assertRaises(ValueError):
                c.check_wire(b"D", old, state.root)
            self.assertNotEqual(c.epoch, state.root)
            new = {257: state.shard_root(1)}
            c.check_wire(s.make_wire(state, new), new, state.root)
            self.assertEqual(c.epoch, state.root)

    def test_tamper_does_not_install_witnesses(self):
        for arm in kim.ARMS:
            state = ix.Index({})
            s, c = kim.Memo(arm), kim.Memo(arm)
            known = {278: state.shard_root(22), 490: state.shard_root(234)}
            wire = s.make_wire(state, known)
            with self.assertRaises(ValueError):
                c.check_wire(wire[:-1] + bytes([wire[-1] ^ 16]), known, state.root)
            self.assertFalse(any(c.certified))
            c.check_wire(wire, known, state.root)
            self.assertEqual(c.epoch, state.root)

    def test_descendant_replaces_one_witness_then_becomes_anchor(self):
        # Merkle node 129 is required for query 256. Slot at depth 8
        # contains current 258, learned as a received witness at a previous
        # root. Baseline must send 129; treatment sends 259. On a later
        # query 259, both avoid querying the root but only treatment can
        # stop immediately. No fabricated directory cache entries.
        for arm, expected in zip(kim.ARMS, (0, 1)):
            state = ix.Index({})
            s, c = kim.Memo(arm), kim.Memo(arm)

            def query(*ns, state=state, s=s, c=c):
                known = {n: current(state, n) for n in ns}
                wire = s.make_wire(state, known)
                c.check_wire(wire, known, state.root)
                return wire

            query(259)  # receive 258
            self.assertEqual(c.lookup(258), current(state, 258))
            state.update(
                [(bytes([250]) + bytes(19), 42)]
            )  # ancestors become ineligible
            wire = query(256, 257)
            self.assertEqual(c.side_descents, expected)
            self.assertEqual(wire[:1], b"S" if expected else b"D")
            # No sibling between the queried 256/257 leaves. The last received
            # position at depth 8 therefore becomes 259 in the treatment only.
            self.assertEqual(len(wire), 227 if expected else 225)
            if expected:
                self.assertEqual(c.lookup(259), current(state, 259))
                self.assertEqual(len(query(259)), 1)
            else:
                self.assertEqual(c.lookup(129), current(state, 129))
                self.assertEqual(len(query(259)), 33)

    def test_point_membership_absence_and_root_changes(self):
        keys = [bytes([n]) + bytes(19) for n in (0, 1, 2, 128, 129)]
        for arm in kim.ARMS:
            state, sess = ix.Index({keys[0]: 9}), kim.setup(arm)
            with ix.codec():
                for i, (query, truth) in enumerate(
                    (
                        ((keys[0],), (9,)),
                        ((keys[1], keys[2]), (0, 0)),
                        ((keys[1], keys[2]), (0, 0)),
                        ((keys[0], keys[3], keys[4]), (4, 0, 0)),
                    )
                ):
                    if i == 3:
                        state.update([(keys[0], 4)])
                    row = r.Row(100 + i, 3, 1, "test", "read", query, (), truth)
                    rec, peak = kim.exchange(arm, sess, "test", row, state)
                    self.assertLessEqual(peak, r.LIMIT)
                    self.assertGreater(rec["reply_B"], 0)
                    if i == 1:
                        self.assertGreater(rec["anchor_hits"], 0)
