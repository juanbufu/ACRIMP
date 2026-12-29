"""Fetch and audit a continuous, preselected 72-hour IdRegistry trace with the original decoder."""

import argparse
import gzip
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.with_name("farcaster-full-reads")
sys.path.insert(0, str(OLD))
import ancestors
import collect
import decode_long
sys.path.insert(0, str(HERE.with_name("farcaster-next72h")))
import extended_decode_next as extended_decode
import opcode_reads
from pause_events import mapping_logs
extended_decode.AUX.update(("pause", "unpause"))

FIRST = 116181850
PER_DAY = 43200
DAYS = 3
LAST = FIRST + DAYS * PER_DAY - 1


def capture():
    # The established downloader advances each cursor to the last returned block.
    census = collect.census
    import tempfile
    census.WORK = Path(tempfile.gettempdir()) / "paper1-confirm72h-calls"
    census.WORK.mkdir(parents=True, exist_ok=True)
    census.LAST = LAST
    (HERE / "days").mkdir(exist_ok=True)
    byday = defaultdict(list)
    with ThreadPoolExecutor(4) as pool:
        starts = range(FIRST, LAST + 1, 5000)
        for lo, rows in zip(starts, pool.map(census.chunk, starts)):
            hi = min(lo + 4999, LAST)
            assert rows[-1]["header"]["number"] == hi
            numbers = [r["header"]["number"] for r in rows]
            assert all(lo <= n <= hi for n in numbers) and numbers == sorted(
                set(numbers)
            )
            for r in rows:
                if r.get("traces"):
                    byday[(r["header"]["number"] - FIRST) // PER_DAY].append(r)
            print(lo, hi, len(rows), flush=True)
    for day in range(DAYS):
        collect.dump(HERE / "days" / f"{day:02}-calls.jsonl.gz", byday[day], True)


def decode():
    ancestors.HERE = HERE
    opcode_reads.DIR = HERE / "oog"
    (HERE / "decoded").mkdir(exist_ok=True)
    with gzip.open(HERE / "initial.json.gz") as initial:
        state = json.load(initial)
    assert len(state) == 348999
    events = defaultdict(list)
    edits = defaultdict(list)
    for event in decode_long.read_rows(HERE / "registry-logs.jsonl.gz"):
        events[(int(event["blockNumber"], 16) - FIRST) // PER_DAY].append(event)
    for r in decode_long.read_rows(HERE / "writes.jsonl.gz"):
        edits[(r["b"] - FIRST) // PER_DAY].append((r["b"], r["tx"], r["writes"]))
    report = []
    methods = decode_long.abi_names()
    previous = (FIRST - 1, 0, 0)
    totals = Counter()
    callers = Counter()
    for day in range(DAYS):
        blocks = list(decode_long.read_rows(HERE / "days" / f"{day:02}-calls.jsonl.gz"))
        bypath = {}
        for b in blocks:
            for f in b["traces"]:
                key = (
                    b["header"]["number"],
                    f["transactionIndex"],
                    tuple(f["traceAddress"]),
                )
                assert key not in bypath
                bypath[key] = f["action"]["from"].lower()
        pre = state.copy()
        readers, audit = extended_decode.decode(blocks, mapping_logs(blocks, events[day], methods), state, methods)
        actual = []
        for r in readers:
            point = (r["b"], r["txi"], r["i"])
            assert previous < point
            previous = point
            r["caller"] = bypath[(r["b"], r["txi"], tuple(r["path"]))]
            assert r["expected"] == [pre.get(key, 0) for key in r["q"]]
            callers[r["caller"]] += 1
            if r["writes"]:
                actual.append((r["b"], r["tx"], r["writes"]))
            for field in ("writes", "tentative", "undo"):
                for key, v in r.get(field, []):
                    if v:
                        pre[key] = v
                    else:
                        del pre[key]
        assert actual == edits[day] and pre == state
        counts = {
            "query_count": len(readers),
            "frames": len(bypath),
            "commits": len(actual),
            "keys": sum(len(r["q"]) for r in readers),
            "transactions": len({r["tx"] for r in readers}),
            "temporary_groups": sum(bool(r.get("tentative")) for r in readers),
            "undo_groups": sum(bool(r.get("undo")) for r in readers),
            "tentative_keys": sum(len(r.get("tentative", [])) for r in readers),
            "undone_keys": sum(len(r.get("undo", [])) for r in readers),
            "rollback_transactions": len({r["tx"] for r in readers if r.get("undo")}),
            "nested_return_writes": sum("write_on_return_of" in r for r in readers),
            "direct_getter_output_checks": audit["direct_getter_output_checks"],
            "positive_signature_checks": audit["positive_signature_checks"],
        }
        totals.update(counts)
        report.append(
            dict(
                day=day,
                **audit,
                **{k: v for k, v in counts.items() if k not in audit},
                end_bindings=len(state),
            )
        )
        collect.dump(HERE / "decoded" / f"{day:02}-reads.jsonl.gz", readers, True)
        print(day, counts, flush=True)
    result = {
        "first": FIRST,
        "last": LAST,
        "source": collect.census.URL,
        "totals": dict(totals),
        "days": report,
        "end_bindings": len(state),
        "sessions": len(callers),
        "caller_counts": dict(callers.most_common()),
    }
    (HERE / "read-audit.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["capture", "decode"])
    args = p.parse_args()
    (capture if args.stage == "capture" else decode)()
