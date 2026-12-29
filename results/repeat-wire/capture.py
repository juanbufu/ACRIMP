"""Capture the first example of the two most common repeat sizes, without changing the codec."""
import csv
import gzip
import json
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from screening.daily_binding import replay as r
from screening.binding_workloads import (adaptive_fused as af, compact_audit as ca,
    compact_router as cr, fresh72_replay as fresh, hybrid_engine as eng,
    hybrid_farcaster4k as common, page4k_index as ix)

OUT = Path(__file__).resolve().parent
with (OUT / "repeat-shapes.csv").open() as f:
    targets = {int(x["first_seq"]) for x in list(csv.DictReader(f))[:2]}
assert targets == {5, 57}
mapping, events = fresh.load_trace(r.ROOT / "work/cache-lifetime/inputs.tsv")
evidence = {}
for arm in ("proofcache", "cmp-router"):
    with ExitStack() as stack:
        log = csv.DictReader(stack.enter_context(gzip.open(OUT.parent / f"cache-lifetime/outputs/{arm}-1d-queries.csv.gz", "rt")))
        stack.enter_context(ix.codec())
        if arm == "cmp-router":
            stack.enter_context(patch.object(eng, "paper_pickle_bench", SimpleNamespace(clients=lambda *_: ca.setup("batch-cache"))))
            stack.enter_context(patch.object(eng, "adaptive_fused", SimpleNamespace(execute=cr.compact_local)))
        state = ix.Index(mapping)
        view, book = common.EditView(state), eng.PriceBook(mapping, False)
        sessions, previous, seq = {}, {}, 0
        for row, who, edits in events:
            if edits:
                book.observe(edits, view)
                state.update(edits)
                continue
            seq += 1
            item = {}
            def capture(frame, event, result):
                if event == "return":
                    d = frame.f_locals
                    if frame.f_code in (af.execute.__code__, ca.exchange.__code__):
                        item.update(request_hex=d["request"].hex(), inner_reply_hex=d["packet"].hex(), reuse_answer=d["skip"])
                    elif frame.f_code is eng.Session.query.__code__:
                        item["router_hint_hex"] = d["hint"].hex()
            if who not in sessions:
                sessions[who] = eng.Session("rent", r.LIMIT)
            if seq in targets:
                sys.setprofile(capture)
            try:
                rec = sessions[who].query(row, state, book, r.DOMAIN)
            finally:
                sys.setprofile(None)
            ref = next(log)
            assert (int(ref["seq"]), int(ref["day"]), ref["caller"]) == (seq, 0, who.hex())
            assert all(rec[k] == int(ref[k]) for k in ("request_B", "reply_B"))
            if seq in targets:
                assert len(bytes.fromhex(item["request_hex"])) == rec["request_B"]
                assert len(bytes.fromhex(item["inner_reply_hex"] + item["router_hint_hex"])) == rec["reply_B"]
                assert previous[who]["address"] == row.q[0].hex() and ref["type"] == "repeat"
                item.update(seq=seq, position=r.POS.unpack(row.version()), address=row.q[0].hex(),
                            caller=who.hex(), fid=row.truth[0], root=state.root.hex(), previous_read_by_caller=previous[who])
                evidence.setdefault(seq, {})[arm] = item
            previous[who] = dict(seq=seq, address=row.q[0].hex(), fid=row.truth[0], root=state.root.hex())
            if seq == max(targets):
                break
for seq, pair in evidence.items():
    a, b = pair["proofcache"], pair["cmp-router"]
    assert a["request_hex"] == b["request_hex"] + "50" and a["router_hint_hex"] == b["router_hint_hex"] == "50"
    pa, pb = (bytes.fromhex(x["inner_reply_hex"]) for x in (a, b))
    assert pa[:76] == pb[:76] and a["root"] == b["root"]
    if seq == 5:
        assert pa == pb and pa[76:] == b"\x01" and a["previous_read_by_caller"]["root"] == a["root"]
    else:
        assert a["root"] != a["previous_read_by_caller"]["root"]
        assert pa[76:78] == pb[76:78] == b"\x00\x00"
        assert pa[78:85] == bytes.fromhex("0000002343002c") and len(pa[85:]) == 32
        assert pb[78] == 0x40 and ca.upper_nodes({2: []})[6] == 5 and len(pb[79:]) == 32
(OUT / "packets.json").write_text(json.dumps(evidence, indent=2) + "\n")
print("Captured and verified both original request/reply pairs.")
