import unittest

from queryscreen import adaptive_bench as bench
from queryscreen.adaptive_roster import measure_roster, RosterState, RosterTransfer


class RosterTransportTests(unittest.TestCase):
    def setUp(self):
        import hashlib
        self.keys = sorted(hashlib.sha256(str(i).encode()).digest()[:20] for i in range(150))
        self.rows = [dict(to=bench.addr(k), transaction_hash=str(i), chain_id=1, block_number=i,
                          log_index=0, token_address="test") for i,k in enumerate(self.keys[:20])]
        self.source = bench.build_source(self.rows)

    def test_roster_and_directory_change_independently(self):
        for mode in ("full", "delta", "adaptive"):
            built = bench.build_method(self.source, "p24")
            state = None
            for i,(roster,expected) in enumerate([(self.keys[:100], "full"),
                        (self.keys[:100], "ref"), (self.keys[1:101], "delta"), (self.keys[-1:], "full")]):
                q = bench.prepare_query(self.rows, roster, str(i))
                r,state = measure_roster(self.source,built,q,i>0,state,mode,return_rows=True)
                self.assertEqual(len(q.gold), r["result_rows"])
                self.assertEqual(q.gold, r["accepted_rows"])
                self.assertIsNot(q.gold, r["accepted_rows"])
                self.assertEqual(state.keys,tuple(roster))
                if mode == "full":
                    expected = "full"
                if mode == "delta" and i == 3:
                    expected = "delta"
                self.assertEqual(r["roster_kind"], expected)
                if expected == "ref":
                    self.assertEqual(r["roster_bytes"], 33)

    def test_wrong_old_wrong_target_and_tampered_payload(self):
        old = RosterState(tuple(self.keys[:100]))
        target = bench.prepare_query(self.rows, self.keys[1:101], "next")
        sender = RosterTransfer("delta", old)
        patch = sender.send(target)
        for bad in (patch[:1]+bytes(32)+patch[33:], patch, b"R"+bytes.fromhex(old.digest)):
            with self.assertRaises(ValueError):
                sender.receive(bad, "0"*64)
        other = RosterTransfer("delta", RosterState(tuple(self.keys[1:101])))
        with self.assertRaises(ValueError):
            other.receive(patch,target.digest)
        with self.assertRaises(ValueError):
            sender.receive(patch[:1]+bytes(32)+patch[33:],target.digest)
        wire = patch[:33]+bench.pack(b'\x03'+bytes(8))
        with self.assertRaises(ValueError):
            sender.receive(wire,target.digest)

    def test_cache_crosses_source_only_on_identical_committed_roster(self):
        first,second = (bench.build_source(rows) for rows in (self.rows[:10],self.rows[10:]))
        state = None
        for i,(src,rows) in enumerate(((first,self.rows[:10]),(second,self.rows[10:]))):
            q = bench.prepare_query(rows,self.keys[:15],str(i))
            m,state = measure_roster(src,bench.build_method(src,"boundary"),q,False,state)
            self.assertEqual(m["roster_kind"], "ref" if i else "full")
            self.assertEqual(m["result_rows"], len(q.gold))
