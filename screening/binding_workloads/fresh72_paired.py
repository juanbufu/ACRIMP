"""Process-isolated five-way CPU/traffic comparison on the frozen next 72 h."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from unittest.mock import patch

from screening.daily_binding import replay as r
from . import adaptive_fused, fresh72_replay as fresh, fresh_miller, hybrid_engine
from . import hybrid_farcaster4k as original, miller_six, page4k_index

ARMS = ("rent", "compact-deep", "compact-leaf", fresh_miller.MILLER, "native-jmt-cache")
OUT = fresh.OUT


def read_rows(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def write_rows(path, rows):
    with path.open("w", newline="") as f:
        csv_out = csv.DictWriter(f, fieldnames=list(rows[0]))
        csv_out.writeheader()
        csv_out.writerows(rows)


def python_arm(arm):
    mapping, events = fresh.load_trace(fresh.INPUT)
    clock = r.NOW
    start = clock()
    state = page4k_index.Index(mapping)
    build = clock() - start
    first = state.root.hex()
    start = clock()
    sessions = {}
    book = hybrid_engine.PriceBook(mapping, False) if arm == "rent" else None
    view = original.EditView(state) if book is not None else None
    setup = clock() - start
    query = update = request = reply = peak = reads = writes = key_reads = 0
    with page4k_index.codec(), patch.object(adaptive_fused, "consume", miller_six.consume_checkpoint):
        for row, who, edits in events:
            if edits:
                start = clock()
                if book is not None:
                    book.observe(edits, view)
                state.update(edits)
                update += clock() - start
                writes += 1
                continue
            start = clock()
            if who not in sessions:
                sessions[who] = (
                    hybrid_engine.Session("rent", r.LIMIT)
                    if book is not None else fresh_miller.setup(arm)
                )
            session = sessions[who]
            setup += clock() - start
            start = clock()
            rec, local_peak = original.exchange(arm, session, who, row, state, book, None)
            query += clock() - start
            # Per-key answers are checked inside exchange. Keep the per-read timing path free of probes.
            peak = max(peak, local_peak)
            request += rec["request_B"]
            reply += rec["reply_B"]
            reads += 1
            key_reads += len(row.q)
    if arm == fresh_miller.MILLER:
        # The independent, identical-byte controls run checked this dynamic LRU every read.
        # The throughput run audits final allocations only, then carries that validated peak.
        end_bytes = max(fresh_miller.persistent(session[0]) for session in sessions.values())
        known = next(v for v in read_rows(OUT/"controls-summary.csv") if v["arm"] == arm)
        assert max(end_bytes,peak) <= int(known["peak_B"]) <= r.LIMIT
        peak = int(known["peak_B"])
    return dict(arm=arm, queries=reads, keys=key_reads, edits=writes, sessions=len(sessions),
                initial_root=first, final_root=state.root.hex(), request_B=request, reply_B=reply,
                bytes=request+reply, peak_B=peak, build_ns=build, setup_ns=setup,
                update_ns=update, query_ns=query, total_ns=build+setup+update+query)


def native_arm(binary, manifest, prior):
    proc = subprocess.run([binary, fresh.INPUT, "farcaster", "caller", "cache", str(r.LIMIT)],
                          check=True, text=True, capture_output=True)
    native, = csv.DictReader(proc.stdout.splitlines())
    assert native["answer_digest"] == manifest["read_answers_sha256"]
    assert native["root_digest"] == prior["position_roots_sha256"]
    return dict(arm=ARMS[-1], queries=int(native["queries"]), keys=int(native["key_reads"]),
                edits=int(native["write_groups"]), sessions=manifest["callers"],
                initial_root=native["initial_root"], final_root=native["final_root"],
                request_B=int(native["request_B"]), reply_B=int(native["reply_B"]), bytes=int(native["bytes"]),
                peak_B=int(native["peak_client_B"]), build_ns=int(native["init_ns"]),
                setup_ns=int(native["session_setup_ns"]), update_ns=int(native["updates_ns"]),
                query_ns=int(native["client_ns"])+int(native["server_ns"]), total_ns=int(native["total_ns"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jmt-binary", type=Path, default=Path("/tmp/proofcache-jmt-target/release/proofcache-native-jmt"))
    parser.add_argument("--python-arm", choices=ARMS[:-1])
    args = parser.parse_args()
    if args.python_arm:
        print(json.dumps(python_arm(args.python_arm)))
        return
    manifest = json.loads(fresh.INPUT.with_suffix(".json").read_text())
    with fresh.INPUT.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == manifest["input_sha256"]
    controls = {q["arm"]:q for q in read_rows(OUT/"controls-summary.csv")}
    assert all(q["read_answers_sha256"] == manifest["read_answers_sha256"] for q in controls.values())
    rent = read_rows(OUT/"rent.csv")[0]
    previous_jmt = read_rows(OUT/"jmt-runs.csv")[0]
    expected = dict(controls, rent=dict(rent, initial_root=controls["compact-deep"]["initial_root"]))
    expected[ARMS[-1]] = dict(previous_jmt, peak_B=previous_jmt["peak_client_B"])
    jmt_summary = json.loads((OUT/"jmt-summary.json").read_text())
    rows = []
    for rep in range(3):
        first = (2 * rep) % len(ARMS)
        for order, arm in enumerate(ARMS[first:] + ARMS[:first]):
            if arm == ARMS[-1]:
                rec = native_arm(args.jmt_binary, manifest, jmt_summary)
            else:
                proc = subprocess.run(
                    [sys.executable,"-m","screening.binding_workloads.fresh72_paired","--python-arm",arm],
                    cwd=r.ROOT, env=dict(os.environ,PYTHONHASHSEED="0"), check=True, text=True, capture_output=True)
                rec = json.loads(proc.stdout)
            ref = expected[arm]
            for field in ("initial_root","final_root"):
                assert rec[field] == ref[field]
            for field in ("request_B","reply_B","bytes","peak_B"):
                assert rec[field] == int(ref[field])
            for k, field in (("queries","queries"),("keys","key_reads"),("edits","write_groups"),("sessions","callers")):
                assert rec[k] == manifest[field]
            assert rec["peak_B"] <= r.LIMIT
            assert rec["total_ns"] == sum(rec[x] for x in ("build_ns","setup_ns","query_ns","update_ns"))
            rows.append(dict(rep=rep, order=order, **rec))
            print(rep, order, arm, rec["bytes"], round(rec["total_ns"]/1e9,3), flush=True)
    write_rows(OUT/"paired-runs.csv", rows)
    results = []
    for arm in ARMS:
        repeats = [x for x in rows if x["arm"] == arm]
        result = dict(arm=arm)
        for k in ("request_B","reply_B","bytes","peak_B"):
            result[k] = repeats[0][k]
        for k in ("total","build","update","query","setup"):
            result[k+"_cpu_s"] = median(x[k+"_ns"] for x in repeats)/1e9
        for base, label in [("rent","rent"),("compact-deep","deep")]:
            base_runs = [x for x in rows if x["arm"] == base]
            result[label+"_saved_pct"] = 100*(1-base_runs[0]["bytes"]/result["bytes"])
            result[label+"_minus_arm_ms"] = median(b["total_ns"]-a["total_ns"]
                                                  for b,a in zip(base_runs,repeats,strict=True))/1e6
        results.append(result)
    write_rows(OUT/"paired-summary.csv",results)


if __name__ == "__main__":
    main()
