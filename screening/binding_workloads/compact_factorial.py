"""Paired batching × persistent history ablation under the identical cached wire codec."""
import argparse
import csv
from unittest.mock import patch

from screening.daily_binding import replay as r
from . import bench, compact_audit as codec, fresh72_replay, native_jmt_proofcache, page4k_index
from .compact_workloads import OUT


class WrittenSlots(bytearray):
    """Record actual dictionary writes, including slot collisions."""
    def __setitem__(self, key, value):
        assert isinstance(key, slice) and key.stop-key.start == 32 and key.start % 32 == 0
        self.written.add(key.start // 32)
        super().__setitem__(key, value)


def branches(keys, memo):
    # All paths read the pre-request snapshot. Commit verified per-key patches in wire order.
    slots, valid, tree = memo.slots, memo.valid, memo.tree
    changes = {}
    nodes = {}
    try:
        for k in keys:
            memo.slots = WrittenSlots(slots)
            memo.slots.written = set()
            memo.valid = valid.copy()
            memo.tree = tree.copy()
            group = r.group([k])
            yield group
            for slot in memo.slots.written:
                start = 32*slot
                changes[slot] = memo.slots[start:start+32]
            n = 256+k[0]
            touched = codec.upper_nodes(group)
            while n:
                touched.append(n)
                n //= 2
            for n in touched:
                nodes[n] = memo.tree[n]
    finally:
        memo.slots, memo.valid, memo.tree = slots, valid, tree
    for slot, value in changes.items():
        slots[32*slot:32*(slot+1)] = value
        valid[slot] = 1
    for n, h in nodes.items():
        tree[n] = h


def separate(session, row, state):
    if len(row.q) == 1:
        return codec.exchange("batch-cache", session, row, state)
    client, sender = session
    # The frozen encoder traverses keys once on the sender and once on the receiver.
    sides = iter((sender, client.memo))
    def split(keys, arm):
        assert arm == "batch-cache"
        return branches(keys,next(sides))
    with patch.object(codec, "exchanges", split):
        rec,peak = codec.exchange("batch-cache", session, row, state)
    assert client.memo.slots == sender.slots and client.memo.valid == sender.valid
    assert client.memo.tree == sender.tree
    return rec,peak


def run(workload):
    old = workload == "earlier-farcaster"
    src = "earlier-farcaster" if old else "farcaster"
    if old:
        initial,events = native_jmt_proofcache.inputs("farcaster")
    else:
        initial,raw = fresh72_replay.load_trace(fresh72_replay.INPUT)
        events = ((row,who,(edits,) if edits else ()) for row,who,edits in raw)
    with (OUT/f"{src}-runs.csv").open() as stream:
        ref = {r["arm"]:r for r in csv.DictReader(stream) if r["rep"]=="0"}
    totals = {key:[0,0] for key in ("separate-cold","separate-warm","joint-cold","joint-warm")}
    n = multi = writes = 0
    peak = 0
    sessions = {}
    state = page4k_index.Index(initial)
    with page4k_index.codec():
        for row,who,changes in events:
            if row is not None and row.q:
                assert tuple(state.pages[page4k_index.page_id(k)].mapping.get(k,0) for k in row.q) == row.truth
                n += 1
                multi += len(row.q) > 1
                if who not in sessions:
                    sessions[who] = [codec.setup("batch-cache") for _ in range(2)]
                # Rerun archived joint arms as a wire equality and final-root cross-check.
                for label, run_one, session in (
                    ("separate-cold",separate,codec.setup("batch-cache")),
                    ("separate-warm",separate,sessions[who][0]),
                    ("joint-cold",None,codec.setup("batch-cache")),
                    ("joint-warm",None,sessions[who][1]),
                ):
                    result, retained = (run_one(session,row,state) if run_one else
                                        codec.exchange("batch-cache",session,row,state))
                    peak = max(peak,retained)
                    vals = (result["request_B"],result["reply_B"])
                    totals[label] = [x+y for x,y in zip(totals[label],vals,strict=True)]
            for group in changes:
                state.update(group)
                writes += 1
    assert peak <= r.LIMIT
    for label,arm in (("joint-cold","batch-cache-cold"),("joint-warm","batch-cache")):
        assert totals[label] == [int(ref[arm][field]) for field in ("request_B","reply_B")]
        assert state.root.hex() == ref[arm]["final_root"] and n == int(ref[arm]["queries"])
        assert writes == int(ref[arm]["writes"])
    assert totals["separate-warm"][0] == totals["joint-warm"][0]
    assert totals["separate-cold"][0] == totals["joint-cold"][0]
    table = dict(workload=workload,queries=n,multi=multi,writes=writes,sessions=len(sessions),
                 peak_B=peak, final_root=state.root.hex())
    table.update({key+"_B":sum(v) for key,v in totals.items()})
    s0,s1,j0,j1 = (sum(v) for v in totals.values())
    table.update(batch_no_history_B=s0-j0,batch_with_history_B=s1-j1,
                 history_no_batch_B=s0-s1,history_with_batch_B=j0-j1,
                 interaction_overlap_B=(s0-j0)-(s1-j1))
    assert table["interaction_overlap_B"] == table["history_no_batch_B"]-table["history_with_batch_B"]
    print(table,flush=True)
    bench.write_csv(OUT/f"factorial-{workload}.csv",[table])


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workload",choices=("earlier-farcaster","farcaster"))
    run(parser.parse_args().workload)
