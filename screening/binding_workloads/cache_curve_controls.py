"""Replay the frozen 4 KiB comparators using the live per-session LRU cap."""
import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import groupby
from statistics import median
from unittest.mock import patch

from screening.daily_binding import replay as r
from . import bench, hybrid_farcaster4k as old, independent_replay as us, page4k_index as ix
from . import page4k_v2 as pages, paper_pickle_bench as frozen

OUT = r.ROOT / "results/cache-curve"
ARMS = ("compact-cache", "compact-leaf", "cached-points")
FRESH = "fresh-points"
BUDGETS = (1024, 64, 128, 256, 384, 512, 4096, 32768)


class ObservedPages(pages.Cache):
    """Count actual LRU eviction separately from replacing an updated page."""
    def __init__(self):
        super().__init__("compact-cache")
        self.storing = None
        self.evictions = 0

    def store(self, idx, page):
        self.storing = idx
        super().store(idx, page)
        self.storing = None

    def unlink(self, idx):
        if self.storing is not None and self.storing != idx:
            self.evictions += 1
        super().unlink(idx)


def initialize(arm):
    if arm == "compact-cache":
        return ObservedPages(), r.NodeMemo(True)
    return old.setup(arm, None)


def archive_rows(deployment):
    filename = "farcaster-0" if deployment == "farcaster" else f"smallpage-cached-{deployment[5:]}-0"
    with gzip.open(old.OUT / f"{filename}-queries.csv.gz", "rt") as f:
        rows = csv.DictReader(f)
        for _, group in groupby(rows, key=lambda row: row.get("seq", row.get("query"))):
            yield {x["arm"]: (int(x["request_B"]), int(x["reply_B"])) for x in group
                   if x["arm"] in (*ARMS, FRESH)}


def events(deployment):
    if deployment == "farcaster":
        with gzip.open(frozen.HOLDOUT / "initial.json.gz", "rt") as f:
            initial = {r.address(k): v for k, v in json.load(f).items()}
        return initial, frozen.input_rows("new72h")
    initial, rows, _ = us.read_inputs()
    return initial, ((row, caller if deployment == "usdc-caller" else payer, [edits] if edits else ())
                     for row, caller, payer, edits in rows)


def run(deployment, budget_kib, rep):
    budget = budget_kib * 1024
    arms = (*ARMS, FRESH) if budget_kib == 1024 else ARMS
    metrics = defaultdict(Counter)
    records = []
    eligible = []
    for arm in arms:
        cache, _ = initialize(arm)
        base = cache.size if cache else 0
        fields = dict(workload=deployment, budget_KiB=budget_kib, arm=arm, rep=rep,
                      initial_cache_B=base)
        if base > budget:
            records.append(dict(**fields, status="infeasible", reason="fixed client arrays exceed cap"))
        else:
            eligible.append((arm, fields))
    if not eligible:
        return records
    truth, rows = events(deployment)
    t = r.NOW()
    state = ix.Index(truth)
    build_ns = r.NOW() - t
    initial_root = state.root.hex()
    sessions = {}
    roots = sha256()
    queries = updates = update_ns = 0
    reference = archive_rows(deployment) if budget_kib == 1024 and rep == 0 else None
    domain = r.DOMAIN if deployment == "farcaster" else us.DOMAIN
    with ix.codec(), patch.object(r, "DOMAIN", domain), patch.object(r, "LIMIT", budget):
        for row, who, changes in rows:
            if row.q:
                assert tuple(truth.get(k, 0) for k in row.q) == row.truth
                roots.update(row.version() + state.root + b"".join(row.q))
                roots.update(b"".join(v.to_bytes(32, "big") for v in row.truth))
                peers = next(reference) if reference is not None else None
                if who not in sessions:
                    clients = sessions[who] = {}
                    for arm, _ in eligible:
                        t = r.NOW()
                        clients[arm] = initialize(arm)
                        metrics[arm]["setup_ns"] += r.NOW() - t
                for arm, _ in r.round_robin(eligible, queries + rep):
                    t = r.NOW()
                    res, peak = old.exchange(arm, sessions[who][arm], who, row, state, None, None)
                    elapsed = r.NOW() - t
                    req, reply = res["request_B"], res["reply_B"]
                    if peers is not None:
                        assert (req, reply) == peers[arm], (deployment, arm, queries)
                    assert peak <= budget
                    acc = metrics[arm]
                    acc.update(request_B=req, reply_B=reply, fetches=res.get("fetches", 0), query_ns=elapsed)
                    acc["peak_B"] = max(acc["peak_B"], peak)
                queries += 1
            for change in changes:
                t = r.NOW()
                state.update(change)
                update_ns += r.NOW() - t
                for key, value in change:
                    if value:
                        truth[key] = value
                    else:
                        truth.pop(key, None)
                updates += 1
    if reference is not None:
        assert next(reference, None) is None
    expected = (60634,14246,25) if deployment == "farcaster" else (20354,126,1 if deployment == "usdc-caller" else 137)
    assert (queries,updates,len(sessions)) == expected and state.root == ix.Index(truth).root
    for arm, fields in eligible:
        acc = metrics[arm]
        evictions = sum(pair[arm][0].evictions for pair in sessions.values()) if arm == "compact-cache" else 0
        records.append(dict(**fields, status="measured", reason="", queries=queries, updates=updates,
                            sessions=len(sessions), wire_B=acc["request_B"]+acc["reply_B"],
                            request_B=acc["request_B"], reply_B=acc["reply_B"], peak_B=acc["peak_B"],
                            fetches=acc["fetches"], page_evictions=evictions, build_ns=build_ns,
                            update_ns=update_ns, setup_ns=acc["setup_ns"], query_ns=acc["query_ns"],
                            total_cpu_s=(build_ns+update_ns+acc["setup_ns"]+acc["query_ns"])/1e9,
                            initial_root=initial_root, final_root=state.root.hex(), truth_sha256=roots.hexdigest(),
                            matched_archive_reads=queries if reference is not None else 0))
    return records


def summarize(reps):
    output = []
    numeric = ("wire_B", "peak_B", "request_B", "reply_B", "queries", "sessions",
               "updates", "fetches", "page_evictions", "initial_cache_B")
    for workload in ("farcaster", "usdc-caller", "usdc-payer"):
        fresh = None
        for budget in BUDGETS:
            runs = []
            for rep in range(reps):
                with (OUT / f"controls-{workload}-{budget}-{rep}.csv").open() as src:
                    runs.append({x["arm"]: x for x in csv.DictReader(src)})
            for arm, first in runs[0].items():
                rows = [run[arm] for run in runs]
                assert len({(row["status"], row["reason"]) for row in rows}) == 1
                rec = {k:first[k] for k in ("workload","budget_KiB","arm","status","reason","initial_cache_B")}
                if first["status"] == "measured":
                    for key in (*numeric,"initial_root","final_root","truth_sha256"):
                        assert len({row[key] for row in rows}) == 1
                    rec.update({key:int(first[key]) for key in numeric})
                    rec.update(reps=reps, total_cpu_s=median(float(row["total_cpu_s"]) for row in rows),
                               matched_archive_reads=first["matched_archive_reads"], truth_sha256=first["truth_sha256"])
                    if arm == FRESH:
                        fresh = rec
                output.append(rec)
            if budget != 1024:
                assert fresh and fresh["peak_B"] == 0
                output.append(dict(fresh,budget_KiB=budget,status="budget-independent",
                                   reason="measured at 1 MiB; stateless code has no per-session stores",
                                   matched_archive_reads=0))
    output.sort(key=lambda row:(row["workload"],int(row["budget_KiB"]),row["arm"]))
    bench.write_csv(OUT/"controls-summary.csv", output)



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workload", choices=("farcaster","usdc-caller","usdc-payer","summary"))
    parser.add_argument("--budgets", nargs="+", type=int, default=BUDGETS)
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--rep", type=int, default=0)
    args = parser.parse_args()
    if args.workload == "summary":
        summarize(args.reps)
        return
    OUT.mkdir(exist_ok=True)
    for budget in args.budgets:
        rows = run(args.workload,budget,args.rep)
        bench.write_csv(OUT/f"controls-{args.workload}-{budget}-{args.rep}.csv",rows)
        print(args.workload,budget,[(x["arm"],x.get("wire_B"),x.get("page_evictions")) for x in rows],flush=True)


if __name__ == "__main__":
    main()
