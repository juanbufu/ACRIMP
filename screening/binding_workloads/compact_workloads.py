"""Replay the compact-proof audit on the original Farcaster and Disperse-USDC workloads."""
import argparse
import csv
import gzip
import json
from collections import Counter
from hashlib import sha256
from time import perf_counter
from unittest.mock import patch

from screening.daily_binding import replay as r
from . import bench, compact_audit, independent_replay, native_jmt_proofcache, page4k_index

OUT = r.ROOT / "results/compact-audit"
OLD = r.ROOT / "results/hybrid-4k"


def archives(workload):
    name = "farcaster" if workload == "farcaster" else f"smallpage-cached-{workload}"
    with (OLD / f"{name}-0.csv").open() as stream:
        ref = next(row for row in csv.DictReader(stream) if row["arm"] == "compact-deep")
    # Only a frozen arm required for both the earlier Farcaster and the two USDC splits.
    expected = {}
    with gzip.open(OLD / f"{name}-0-queries.csv.gz", "rt") as stream:
        for row in csv.DictReader(stream):
            if row["arm"] == "compact-deep":
                expected[int(row["seq"])] = int(row["request_B"]), int(row["reply_B"])
    return ref, expected


def run(workload, rep, initial, events, ref, expected):
    prefix = "earlier-farcaster" if workload == "farcaster" else f"usdc-{workload}"
    moment = perf_counter()
    start = r.NOW()
    state = page4k_index.Index(initial)
    build = r.NOW() - start
    initial_root = state.root.hex()
    assert initial_root == ref["initial_root"]
    counts = {arm: Counter() for arm in compact_audit.ARMS}
    lengths = {arm: sha256() for arm in counts}
    sessions = {}
    digest = sha256()
    prev = b""
    edits = update = seq = batch = keys = 0
    domain = r.DOMAIN if workload == "farcaster" else independent_replay.DOMAIN
    queryrows = []
    with page4k_index.codec(), patch.object(r, "DOMAIN", domain):
        for row, who, changes in events:
            pos = row.version()
            assert pos > prev
            prev = pos
            if row.q:
                assert tuple(state.pages[page4k_index.page_id(k)].mapping.get(k, 0)
                             for k in row.q) == row.truth
                if workload != "farcaster":
                    digest.update(pos + state.root + b"".join(row.q) + bytes(row.truth))
                if who not in sessions:
                    bag = sessions[who] = {}
                    for arm in counts:
                        start = r.NOW()
                        bag[arm] = compact_audit.setup(arm)
                        counts[arm]["setup_ns"] += r.NOW() - start
                batch += len(row.q) > 1
                keys += len(row.q)
                for arm in r.round_robin(compact_audit.ARMS, seq + rep):
                    start = r.NOW()
                    rec, peak = compact_audit.exchange(arm, sessions[who][arm], row, state)
                    counts[arm]["query_ns"] += r.NOW() - start
                    req, rsp = rec["request_B"], rec["reply_B"]
                    assert peak <= r.LIMIT
                    if arm == "compact-deep":
                        assert (req, rsp) == expected[seq]
                    counts[arm]["request_B"] += req
                    counts[arm]["reply_B"] += rsp
                    counts[arm]["peak_B"] = max(counts[arm]["peak_B"], peak)
                    lengths[arm].update(req.to_bytes(4, "big") + rsp.to_bytes(4, "big"))
                    if not rep:
                        queryrows.append((seq, pos.hex(), who, len(row.q), arm, req, rsp))
                seq += 1
            for group in changes:
                start = r.NOW()
                state.update(group)
                update += r.NOW() - start
                edits += 1
    assert state.root.hex() == ref["final_root"]
    assert seq == len(expected)
    assert edits == int(ref["edits"])
    assert len(sessions) == int(ref["sessions"])
    if workload != "farcaster":
        assert digest.hexdigest() == ref["read_root_truth_sha256"]
    wall = perf_counter() - moment
    if not rep:
        path = OUT / f"{prefix}-queries.csv.gz"
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wt", compresslevel=1, newline="") as stream:
            out = csv.writer(stream)
            out.writerow(("seq0", "position", "session", "keys", "arm", "request_B", "reply_B"))
            out.writerows(queryrows)
        tmp.replace(path)
    rows = []
    for arm, c in counts.items():
        rows.append(dict(workload=workload, rep=rep, arm=arm, queries=seq, keys=keys,
                         multi_key=batch, writes=edits, sessions=len(sessions), cap_B=r.LIMIT,
                         request_B=c["request_B"], reply_B=c["reply_B"], bytes=c["request_B"]+c["reply_B"],
                         peak_B=c["peak_B"], build_ns=build, update_ns=update,
                         setup_ns=c["setup_ns"], query_ns=c["query_ns"],
                         total_ns=build+update+c["setup_ns"]+c["query_ns"],
                         all_arms_wall_s=wall, wire_sha256=lengths[arm].hexdigest(),
                         initial_root=initial_root, final_root=state.root.hex()))
    print(workload, rep, [(v["arm"], v["bytes"]) for v in rows], flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workload", choices=["farcaster","caller","payer"])
    args = parser.parse_args()
    workload = args.workload
    overall = perf_counter()
    reference, expected = archives(workload)
    archived_s = perf_counter() - overall
    clock = perf_counter()
    initial, events = native_jmt_proofcache.inputs(workload)
    events = list(events)
    loaded_s = perf_counter() - clock
    OUT.mkdir(exist_ok=True)
    rows = []
    for rep in range(3):
        rows.extend(run(workload, rep, initial, events, reference, expected))
    for arm in compact_audit.ARMS:
        assert len({(v["wire_sha256"],v["peak_B"]) for v in rows if v["arm"]==arm}) == 1
    prefix = "earlier-farcaster" if workload == "farcaster" else f"usdc-{workload}"
    bench.write_csv(OUT / f"{prefix}-runs.csv", rows)
    (OUT / f"{prefix}-wall.json").write_text(json.dumps(dict(
        archive_lookup_wall_s=archived_s, trace_load_wall_s=loaded_s,
        total_process_wall_s=perf_counter()-overall, reps=3, arms=list(compact_audit.ARMS),
    ), indent=2)+"\n")


if __name__ == "__main__":
    main()
