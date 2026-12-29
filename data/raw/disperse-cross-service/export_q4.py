"""Offline export of the previously audited, retrospective 2025 Q4 reference window."""
from collections import Counter
from pathlib import Path
import gzip
import hashlib
import json
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from screening.binding_workloads import independent_source as src

DISPERSE = "0xd152f549545093347a162dce210e7293f1452150"

def order(event):
    return event["b"], event["txi"], event["i"]

def main():
    initial = src.load(src.OUT / "initial.json.gz")
    final = src.load(src.OUT / "final.json.gz")
    assert set(initial) == set(src.load(src.REGISTRY / "initial.json"))
    assert set(final) == set(src.load(src.REGISTRY / "final.json"))
    source_audit = src.load(src.OUT / "audit.json")
    with gzip.open(src.OUT / "events.jsonl.gz","rt") as f:
        events = [json.loads(line) for line in f]
    reads, writes = src.reads(), src.writes()
    assert not {r["tx"] for r in reads} & {r["tx"] for r in writes}
    assert sorted(reads + writes,key=order) == events
    assert len({order(e) for e in events}) == len(events)
    state = dict(initial)
    previous_key = None
    counts = Counter()
    lines = [f"I\t{k[2:]}\t{v}" for k,v in sorted(state.items())]
    first,last = source_audit["blocks"]
    for event in events:
        pos = order(event)
        assert first <= pos[0] <= last
        if event["q"]:
            key, = event["q"]
            value, = event["expected"]
            assert state.get(key,0) == value and event["caller"] == DISPERSE
            group = "first" if previous_key is None else "repeat" if previous_key == key else "switch"
            lines.append(f"Q\t{struct.pack('>III',*pos).hex()}\t{DISPERSE[2:]}\t{group}\t{key[2:]}={value}")
            counts[group] += 1
            counts["queries"] += 1
            counts["positive_queries"] += value
            previous_key = key
        else:
            (key,value), = event["writes"]
            counts["writes"] += 1
            counts["changed_writes"] += int(state.get(key,0) != value)
            lines.append(f"W\t{key[2:]}={value}")
            if value:
                state[key] = value
            else:
                state.pop(key,None)
    assert state == final
    assert (counts["queries"], counts["writes"], counts["changed_writes"], counts["positive_queries"]) == tuple(
        source_audit[k] for k in ("queries", "admin_events", "changed_events", "positive_reads"))
    body = ("\n".join(lines)+"\n").encode("ascii")
    stream = HERE / "q4-reference.tsv.gz"
    stream.write_bytes(gzip.compress(body,mtime=0))
    assert gzip.decompress(stream.read_bytes()) == body
    report = dict(scope="retrospective, previously used 2025 Q4; not the January holdout",**counts,
                  initial_members=len(initial),final_members=len(final),payment_txs=source_audit["payment_txs"],
                  failed_txs=source_audit["failed_payment_txs"],start_block=first,end_block=last,
                  key_bytes=20,value_bytes=1,slot_offset=18,sha256=hashlib.sha256(body).hexdigest())
    (HERE / "q4-audit.json").write_text(json.dumps(report,indent=2)+"\n")
    print(report)

if __name__ == "__main__":
    main()
