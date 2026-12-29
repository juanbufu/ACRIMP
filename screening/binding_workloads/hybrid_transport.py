"""Measure sampled delivery of authenticated final-hybrid frames over a paced TCP connection."""
import argparse
import csv
import gzip
import json
import math
import random
import statistics
import sys
from collections import Counter, defaultdict
from unittest.mock import patch

from screening.daily_binding import replay as r
from . import adaptive_fused, bench, hybrid_engine, hybrid_farcaster4k, independent_replay
from . import native_jmt_proofcache, page4k_index, roster_confirmation, smallpage_usdc, transport_probe

OUT = r.ROOT / "results/hybrid-transport"
ARCHIVE = r.ROOT / "results/hybrid-4k"
WORKLOADS = ("farcaster", "caller", "payer")
SIZE, SEED = 64, 20261107


def capture(name):
    is_far = name == "farcaster"
    arms = ("rent", "count", "compact-leaf") if is_far else ("rent", "count", "capacity", "compact-leaf")
    stem = "farcaster-0" if is_far else f"smallpage-cached-{name}-0"
    n = 60634 if is_far else 20354
    rng = random.Random(SEED)
    ids = {rng.randrange(s*n//SIZE, (s+1)*n//SIZE) for s in range(SIZE)}
    expected = {}
    extra = {}
    # Include the first purchased snapshot and the first non-empty delta as separate
    # diagnostics. These two deliberately chosen reads never alter the sampled means.
    with gzip.open(ARCHIVE / f"{stem}-queries.csv.gz", "rt") as f:
        for rec in csv.DictReader(f):
            i, arm = int(rec["seq"]), rec["arm"]
            if arm in arms:
                if not is_far and arm == "rent":
                    for k in ("snapshot_n", "delta_n"):
                        if int(rec[k]) and k not in extra:
                            extra[k] = i
                if i in ids or not is_far:
                    expected[i, arm] = int(rec["request_B"]), int(rec["reply_B"])
    selected = ids | set(extra.values())
    initial, events = native_jmt_proofcache.inputs(name)
    domain = r.DOMAIN if is_far else independent_replay.DOMAIN
    state = page4k_index.Index(initial)
    book = hybrid_engine.PriceBook(initial, not is_far)
    view = hybrid_farcaster4k.EditView(state)
    sessions, samples, totals = {}, [], Counter()
    reads = 0
    with (page4k_index.codec(), patch.object(r, "DOMAIN", domain),
          patch.object(roster_confirmation, "Client", smallpage_usdc.CachedFullClient)):
        for row, who, edits in events:
            if row.q:
                if who not in sessions:
                    sessions[who] = {arm: hybrid_farcaster4k.setup(arm, None) for arm in arms}
                for arm in arms:
                    frames = []
                    def observe(frame, event, val):
                        if event == "return" and val is not None:
                            if frame.f_code in (adaptive_fused.execute.__code__, roster_confirmation.exchange.__code__):
                                frames.extend([frame.f_locals["request"], frame.f_locals["packet"]])
                            elif frame.f_code is hybrid_engine.Session.query.__code__ and not val["full_n"]:
                                assert val["rounds"] == 1
                                frames[1] += frame.f_locals["hint"]
                    if reads in selected:
                        sys.setprofile(observe)
                    try:
                        entry, peak = hybrid_farcaster4k.exchange(arm, sessions[who][arm], who, row, state, book, None)
                    finally:
                        if reads in selected:
                            sys.setprofile(None)
                    assert peak <= r.LIMIT and entry.get("rounds",1) == 1
                    lengths = (entry["request_B"], entry["reply_B"])
                    totals[arm] += sum(lengths)
                    if reads in selected:
                        assert len(frames) == 2 and tuple(map(len, frames)) == lengths == expected[reads, arm]
                        mode = next((mode for mode in ("snapshot","delta","unchanged") if entry.get(mode+"_n")), "local")
                        samples.append(dict(i=reads, arm=arm, sample=reads in ids, mode=mode,
                                            req=frames[0].hex(), reply=frames[1].hex()))
                reads += 1
            for edit in edits:
                book.observe(edit, view)
                state.update(edit)
    with (ARCHIVE / f"{stem}.csv").open() as f:
        refs = {rec["arm"]:rec for rec in csv.DictReader(f)}
    for arm in arms:
        assert totals[arm] == int(refs[arm]["request_B"]) + int(refs[arm]["reply_B"])
        assert state.root.hex() == refs[arm]["final_root"]
    assert reads == n and len(samples) == len(selected)*len(arms)
    if not is_far:
        assert set(extra) == {"snapshot_n","delta_n"}
    with gzip.open(OUT / f"{name}-frames.json.gz", "wt") as f:
        json.dump(samples, f)
    print(name, n, len(samples), extra, dict(totals), flush=True)


def probe():
    observations = []
    for name in WORKLOADS:
        with gzip.open(OUT / f"{name}-frames.json.gz", "rt") as f:
            raw = json.load(f)
        records = {(x["i"], x["arm"]):x for x in raw}
        ids = sorted({x["i"] for x in raw})
        arms = list(dict.fromkeys(x["arm"] for x in raw))
        for rep in range(3):
            sequence = []
            for j,i in enumerate(ids):
                order = list(r.round_robin(arms, j+rep))
                if (j+rep)%2:
                    order.reverse()
                for arm in order:
                    x = records[i,arm]
                    sequence.append((i,arm,bytes.fromhex(x["req"]),bytes.fromhex(x["reply"])))
                if j%16 == 0:
                    for size in (1,4096):
                        sequence.append((i,"cal-"+str(size),b"q",b"a"*size))
            for link,rate,rtt in r.round_robin(transport_probe.LINKS, rep):
                def save(i, arm, req, reply, elapsed):
                    x = records.get((i,arm), {})
                    observations.append(dict(workload=name, link=link, rep=rep, seq=i, arm=arm,
                                             sample=int(x.get("sample", False)), mode=x.get("mode","calibration"),
                                             request_B=len(req), reply_B=len(reply), elapsed_ns=elapsed))
                transport_probe.measure(sequence, rate, rtt, save)
    bench.write_csv(OUT / "observations.csv", observations)
    series = defaultdict(list)
    for row in observations:
        if row["sample"] or row["mode"] == "calibration":
            series[row["workload"],row["link"],row["arm"],row["rep"]].append(row["elapsed_ns"]/1e6)
    totals = []
    for (name,link,arm,rep), values in series.items():
        if not arm.startswith("cal-"):
            assert len(values) == SIZE
        totals.append(dict(workload=name,link=link,arm=arm,rep=rep,n=len(values),mean_ms=statistics.mean(values),
                           p50_ms=statistics.median(values),p95_ms=sorted(values)[math.ceil(.95*len(values))-1]))
    bench.write_csv(OUT / "by-run.csv", totals)
    differences = []
    for name in WORKLOADS:
        for link,_,_ in transport_probe.LINKS:
            for rep in range(3):
                paired = {
                    row["arm"]: row["mean_ms"] for row in totals
                    if (row["workload"], row["link"], row["rep"]) == (name, link, rep)
                    and not row["arm"].startswith("cal-")
                }
                for arm, mean in paired.items():
                    differences.append(dict(workload=name, link=link, rep=rep, arm=arm,
                                            rent_minus_arm_mean_ms=paired["rent"]-mean))
    bench.write_csv(OUT / "paired-means.csv", differences)
    print("verified TCP exchanges", len(observations), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=(*WORKLOADS,"probe"))
    arg = parser.parse_args().phase
    if arg == "probe":
        probe()
    else:
        capture(arg)
