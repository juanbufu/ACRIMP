"""Synthetic checks of selection, single verification, wire parity and capacity."""
from unittest import TestCase
from unittest.mock import patch

from screening.daily_binding import replay as r
from screening.binding_workloads import (
    adaptive_fused, compact_audit, ens_bench_kernel as ens, hybrid_engine, page4k_index as ix,
    paper_pickle_bench,
)
from screening.three_way import local
from screening.three_way.kernel import ARMS, run


def names():
    return [bytes([i, 1]) + bytes(29) + bytes([i]) + bytes(20) for i in range(256)]


def row(i, query, mapping):
    return r.Row(i, 0, 0, "", "", tuple(query), (), tuple(mapping.get(k, 0) for k in query))


class ThreeWayTest(TestCase):
    def test_switches_with_one_verification_and_shared_cache(self):
        keys = names()
        mapping = {key: i + 1 for i, key in enumerate(keys)}
        with ens.ens_codec("proofcache"):
            state = ix.Index(mapping)
            client, sender = paper_pickle_bench.clients("compact-deep", None)
            state.sender, sender.state = sender, state
            for i, (query, expected) in enumerate(((keys[::2], "A"), (keys[::2], "B"),
                                                    ([keys[10]], "A"), ([keys[11]], "A"),
                                                    (keys[::2], "B"))):
                event = row(i, query, mapping)
                client.memo.begin(query)
                with (patch.object(local, "receive_a", wraps=local.receive_a) as a,
                      patch.object(adaptive_fused, "consume", wraps=adaptive_fused.consume) as b):
                    rec = local.exchange("auto", event, client, sender, state, {})
                    self.assertEqual(a.call_count + b.call_count, 1)
                self.assertEqual((rec["a_n"], rec["b_n"]), (int(expected == "A"), int(expected == "B")))
                self.assertEqual(client.memo.tree, sender.tree)
                self.assertEqual(client.memo.slots, sender.slots)
                self.assertEqual(client.memo.valid, sender.valid)
                mapping[keys[1]] = i + 900
                state.update([(keys[1], mapping[keys[1]])])

    def test_fixed_wire_matches_prior_codecs(self):
        keys = names()
        mapping = {keys[0]: 4, keys[5]: 7}
        with ens.ens_codec("proofcache"):
            state = ix.Index(mapping)
            for policy in ("A", "B"):
                client, sender = paper_pickle_bench.clients("compact-deep", None)
                prior = compact_audit.setup("batch-cache" if policy == "A" else "compact-deep")
                for i, q in enumerate(((keys[0], keys[1]), (keys[0],), (keys[0],), (keys[5], keys[1]))):
                    event = row(i, q, mapping)
                    client.memo.begin(q)
                    state.sender, sender.state = sender, state
                    tested = local.exchange(policy, event, client, sender, state, {})
                    mode = "batch-cache" if policy == "A" else "compact-deep"
                    previous, _ = compact_audit.exchange(mode, prior, event, state)
                    self.assertEqual(tested["reply_B"], previous["reply_B"])
                    old_point_flags = len(r.group(q)) if policy == "B" else 0
                    self.assertEqual(tested["request_B"] + old_point_flags, previous["request_B"])

    def test_all_arms_agree_and_charge_offsets(self):
        keys = names()
        mapping = {keys[0]: 1}
        after = {keys[0]: 2, keys[2]: 8}
        events = [(row(1, keys[:2], mapping), "x", list(after.items())),
                  (row(2, keys[:3], after), "x", []), (row(3, keys[:1], after), "y", [])]
        rows = [run(arm, mapping, events) for arm in ARMS]
        self.assertEqual(len({rec["final_root"] for rec in rows}), 1)
        self.assertEqual(len({rec["initial_root"] for rec in rows}), 1)
        for rec in rows:
            self.assertEqual((rec["verified_queries"], rec["updates"]), (3, 2))
            self.assertEqual(rec["request_B"] + rec["reply_B"], rec["bytes"])
            self.assertLessEqual(rec["peak_B"], r.LIMIT)
            self.assertEqual(rec["total_ns"], sum(rec[k] for k in ("build_ns", "setup_ns", "query_ns", "update_ns")))
        # Tiny table is already full on the first capacity-policy request.
        self.assertEqual(next(rec["c_n"] for rec in rows if rec["arm"] == "C"), 3)

    def test_capacity_exit_denial_and_local_retry(self):
        # Use a synthetic small limit that still holds the deep cache; populate just
        # enough table records to cross it with one update after a verified snapshot.
        limit = 341000
        count = (limit - hybrid_engine.ROUTE_STORAGE - 512) // 72
        def key(i):
            return (i % 4096 << 4).to_bytes(2, "big") + bytes(46) + i.to_bytes(4, "big")
        mapping = {key(i): i+1 for i in range(count)}
        event = row(0, [key(0)], mapping)
        with ens.ens_codec("proofcache"):
            state = ix.Index(mapping)
            book = hybrid_engine.PriceBook(mapping, False)
            session = hybrid_engine.Session("capacity", limit)
            dispatch = type("Dispatch", (), {"execute": staticmethod(
                lambda *args: local.exchange("A", *args))})
            with patch.object(hybrid_engine, "adaptive_fused", dispatch):
                first = session.query(event, state, book, r.DOMAIN)
                self.assertEqual(first["full_n"], 1)
                from screening.binding_workloads.hybrid_farcaster4k import EditView
                change = [(key(count), 1)]
                book.observe(change, EditView(state))
                state.update(change)
                second = session.query(row(1, [key(count)], {key(count): 1}), state, book, r.DOMAIN)
                self.assertEqual((second["exit_n"], second["rounds"], second["a_n"]), (1, 2, 1))
                self.assertIsNone(session.table)
                self.assertGreater(second["control_B"], r.POS.size)

    def test_reject_corrupt_selected_bodies(self):
        keys = names()
        for policy in ("A", "B", "auto"):
            mapping = {keys[0]: 1}
            with ens.ens_codec("proofcache"):
                state = ix.Index(mapping)
                client, sender = paper_pickle_bench.clients("compact-deep", None)
                sender.state = state
                client.memo.begin(keys[:1])
                original = local.payload
                def corrupt(*args):
                    encoded = original(*args)
                    return encoded[:-1] + bytes([encoded[-1] ^ 1])
                with patch.object(local, "payload", corrupt), self.assertRaises(ValueError):
                    local.exchange(policy, row(0, keys[:1], mapping), client, sender, state, {})
