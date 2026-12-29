"""Replay the existing authenticated boolean roster on a completed five-arm input.
Run from the repository root with PYTHONPATH=. python3 results/cross-service/snapshot_check.py INPUT NAME.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from unittest.mock import patch

from screening.daily_binding import auth, replay as r
from screening.binding_workloads import cross_service_confirmation as five
from screening.binding_workloads import hybrid_engine as engine, page4k_index as ix
from screening.binding_workloads import hybrid_farcaster4k as common
from screening.binding_workloads import roster_confirmation as roster, smallpage_usdc as usdc

OUT = Path(__file__).resolve().parent


def replay(path, name):
    domain = ("proofcache-cross-service-v1/" + name).encode("ascii")
    with patch.object(auth, "VALUE_BYTES", 1), patch.object(r, "DOMAIN", domain), ix.codec():
        initial, events = five.read_trace(path)
        started = r.NOW()
        state = ix.Index(initial)
        build_ns = r.NOW() - started
        started = r.NOW()
        book, view = engine.PriceBook(initial, True), common.EditView(state)
        setup_ns = r.NOW() - started
        initial_root = state.root.hex()
        first_members = max_members = book.members
        sessions, groups = {}, defaultdict(Counter)
        writes = write_keys = update_ns = book_update_ns = 0
        roots, answers, wire = (hashlib.sha256() for _ in range(3))
        for row, who, group, changes in events:
            if row is None:
                started = r.NOW()
                book.observe(changes, view)
                book_update_ns += r.NOW() - started
                started = r.NOW()
                state.update(changes)
                update_ns += r.NOW() - started
                max_members = max(max_members, book.members)
                writes += 1
                write_keys += len(changes)
                continue
            if who not in sessions:
                started = r.NOW()
                sessions[who] = [usdc.CachedFullClient(), None]
                setup_ns += r.NOW() - started
            started = r.NOW()
            client, cursor = sessions[who]
            rec, mode, payload = roster.exchange(row, client, cursor, book.journal, state, book.members, domain)
            sessions[who][1] = len(book.journal)
            elapsed = r.NOW() - started
            if client.root != state.root or client.peak + engine.ROUTE_STORAGE > r.LIMIT:
                raise ValueError("unverified or oversize roster")
            stats = groups[group]
            stats["cpu_ns"] += elapsed
            stats["queries"] += 1
            stats["keys"] += len(row.q)
            stats[mode] += 1
            stats["payload_B"] += payload
            stats["request_B"] += rec["request_B"]
            stats["reply_B"] += rec["reply_B"]
            stats["peak_B"] = max(stats["peak_B"], client.peak)
            pos = row.version()
            roots.update(pos + state.root)
            answers.update(pos + r.U16.pack(len(row.q)))
            for k, v in zip(row.q, row.truth, strict=True):
                answers.update(k + bytes([v]))
            wire.update(five.WIRE_COUNTS.pack(rec["request_B"], rec["reply_B"]))
        total = sum(groups.values(), Counter())
        total["peak_B"] = max(s["peak_B"] for s in groups.values())
        total["cpu_ns"] += build_ns + setup_ns + book_update_ns + update_ns
        groups["all"] = total
        for s in groups.values():
            assert s["queries"] == s["F"] + s["D"] + s["U"]
            assert s["request_B"] + s["reply_B"] == 89 * s["queries"] + s["payload_B"]
        with path.open("rb") as fp:
            input_hash = hashlib.file_digest(fp, "sha256").hexdigest()
        return dict(input_sha256=input_hash, initial_root=initial_root, final_root=state.root.hex(),
                    position_roots=roots.hexdigest(), answer_sha256=answers.hexdigest(),
                    wire_sha256=wire.hexdigest(), clients=len(sessions), queries=total["queries"],
                    peak_B=total["peak_B"], peak_with_reserve_B=total["peak_B"] + engine.ROUTE_STORAGE,
                    max_conservative_admission_B=65536 + max_members * 64 + engine.ROUTE_STORAGE,
                    initial_members=first_members, max_members=max_members, writes=writes, write_keys=write_keys,
                    journal_B=len(book.journal), largest_page_B=state.max_used, build_ns=build_ns,
                    setup_ns=setup_ns, update_ns=update_ns, book_update_ns=book_update_ns, groups=dict(groups))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("name")
    parser.add_argument("--worker", action="store_true")
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(replay(args.input, args.name)))
        return
    with patch.object(auth, "VALUE_BYTES", 1):
        usdc.selfcheck(usdc.CachedFullClient)
    references = json.loads((OUT / f"bench-{args.name}-runs.json").read_text())
    assert references["key_bytes"] == 20 and references["value_bytes"] == 1
    refs = [x for x in references["runs"] if x["arm"] == five.ARMS[0]]
    runs = [json.loads(subprocess.check_output(
        [sys.executable, str(Path(__file__).resolve()), str(args.input), args.name, "--worker"],
        env=dict(os.environ, PYTHONHASHSEED="0"), text=True)) for _ in range(3)]
    for run, ref in zip(runs, refs, strict=True):
        for field in ("input_sha256", "queries", "writes", "write_keys", "clients", "initial_members",
                      "position_roots", "answer_sha256", "initial_root", "final_root", "largest_page_B"):
            assert run[field] == ref[field], field
    for field in ("wire_sha256", "peak_B", "peak_with_reserve_B", "max_conservative_admission_B"):
        assert len({run[field] for run in runs}) == 1, field
    summary = {}
    for group in ("all", *five.STRATA):
        if group not in runs[0]["groups"]:
            continue
        records = [run["groups"][group] for run in runs]
        sample = records[0]
        for field in ("queries", "keys", "request_B", "reply_B", "peak_B", "F", "D", "U", "payload_B"):
            assert len({rec.get(field, 0) for rec in records}) == 1, (group, field)
        timing = [s["cpu_ns"] / 1e9 for s in records]
        baseline = refs[0]["groups"][group]
        assert all(s["queries"] == baseline["queries"] for s in records)
        wire = sample["request_B"] + sample["reply_B"]
        deep = baseline["request_B"] + baseline["reply_B"]
        summary[group] = dict(queries=sample["queries"], bytes=wire, deep_bytes=deep,
                              deep_saved_B=wire - deep, deep_saved_pct=100 * (wire - deep)/wire,
                              cpu_median_s=median(timing), cpu_min_s=min(timing), cpu_max_s=max(timing),
                              deep_cpu_median_s=median(ref["groups"][group]["cpu_ns"]/1e9 for ref in refs),
                              snapshots=sample.get("F", 0), deltas=sample.get("D", 0),
                              unchanged=sample.get("U", 0), wire_payload_B=sample["payload_B"])
    peak = runs[0]["peak_with_reserve_B"]
    report = dict(scenario=args.name, method="fixed cached full boolean roster with on-demand delta",
                  cpu_scope=references["cpu_scope"].replace("and PICKLE publisher", "and roster journal"),
                  cpu_sensitivity="Absolute CPU medians and min/max across three new processes. Deep timings were run in a separate batch; cross-method CPU differences are unpaired.",
                  wire_scope="Actual client request and server response; each client downloads its initial roster on first read. Position and root authenticate every result.",
                  cache_measurement="Max retained client roster bytes measured by the existing CPython sizing rule (counts repeated empty tuples). 256 additional bytes reserved. Server journal and transient decoding workspace excluded by the common persistent cache definition.",
                  max_resident_with_reserve_B=peak,
                  max_conservative_admission_B=runs[0]["max_conservative_admission_B"],
                  fits_measured_peak={f"{k}KiB":peak<=k*1024 for k in (64,256,512,1024)},
                  summary=summary, runs=runs)
    (OUT / f"snapshot-{args.name}.json").write_text(json.dumps(report, indent=2) + "\n")
    print(args.name, report["max_resident_with_reserve_B"], summary["all"], summary.get("switch"))


if __name__ == "__main__":
    main()
