"""Paired comparison on the original USDC authenticated index, with frozen policies."""

import argparse
import csv
import gzip
from collections import Counter, defaultdict
from hashlib import sha256
from statistics import median
from unittest.mock import patch

from screening.daily_binding import replay as r

from . import bench, pickle_port
from . import hybrid_bench as old
from . import independent_replay as ind
from . import paper_pickle_bench as point
from .hybrid_engine import PriceBook, Session
from .roster_confirmation import Client as RosterClient

OUT = r.ROOT / "results/hybrid-4k"
ARMS = (*point.ARMS, old.WHOLE, *old.POLICIES)
SPLITS = ("caller", "payer")
PICKLE = "pickle-demand"


def expected(split):
    """Per-query oracle for both old benchmark series, including their common deep arm."""
    lookup = {}
    files = (
        (old.OUT / f"usdc-{split}-0-queries.csv.gz", "query"),
        (ind.OUT / f"{split}-0-queries.csv.gz", "query_id"),
    )
    for path, index in files:
        with gzip.open(path, "rt") as src:
            for rec in csv.DictReader(src):
                key = (int(rec[index]), rec["arm"])
                value = (int(rec["request_B"]), int(rec["reply_B"]))
                if key in lookup:
                    assert lookup[key] == value
                lookup[key] = value
    return lookup


def run(split, rep):
    initial, events, digest = ind.read_inputs()
    refs = expected(split)
    ref = old.records(old.OUT / f"usdc-{split}-0.csv")[0]
    tick = r.NOW()
    state = old.ServingState(initial)
    build_ns = r.NOW() - tick
    initial_root = state.root.hex()
    tick = r.NOW()
    book = PriceBook(initial, True)
    book_ns = r.NOW() - tick
    tick = r.NOW()
    journal, members = bytearray(), len(initial)
    roster_ns = r.NOW() - tick
    tick = r.NOW()
    pub = pickle_port.Publisher()
    pub_ns = r.NOW() - tick
    clients, costs = {}, defaultdict(Counter)
    query_count = edit_count = update_ns = 0
    roots = sha256()
    path = OUT / f"usdc-{split}-{rep}-queries.csv.gz"
    tmp = path.with_suffix(".tmp")
    with (
        patch.object(r, "DOMAIN", ind.DOMAIN),
        gzip.open(tmp, "wt", compresslevel=1) as dest,
    ):
        out = csv.writer(dest)
        out.writerow(
            (
                "query",
                "block",
                "txi",
                "i",
                "session",
                "arm",
                "request_B",
                "reply_B",
                "cpu_ns",
                "mode",
                "rounds",
            )
        )
        for row, caller, payer, edits in events:
            if row.q:
                who = caller if split == "caller" else payer
                roots.update(row.version() + state.root + b"".join(row.q))
                roots.update(b"".join(v.to_bytes(8, "big") for v in row.truth))
                if who not in clients:
                    bag = clients[who] = {}
                    for arm in ARMS:
                        t = r.NOW()
                        if arm in old.POLICIES:
                            bag[arm] = Session(arm, r.LIMIT)
                        elif arm == old.WHOLE:
                            bag[arm] = [RosterClient(), None]
                        else:
                            bag[arm] = point.clients(arm, pub)
                        costs[arm]["init_ns"] += r.NOW() - t
                for arm in r.round_robin(ARMS, query_count + rep):
                    bag = clients[who][arm]
                    t = r.NOW()
                    if arm in old.POLICIES:
                        res = bag.query(row, state, book, ind.DOMAIN)
                    elif arm == old.WHOLE:
                        res = old.fixed_query(
                            arm, bag, row, state, journal, members, ind.DOMAIN
                        )
                    else:
                        client, sender = bag
                        state.sender, sender.state = sender, state
                        client.memo.begin(row.q)
                        if arm == PICKLE:
                            pub.subscribe(who, (row.q[0][0],), state)
                        res = old.adaptive_fused.execute(row, client, sender, state, {})
                        res.update(peak_B=client.peak, rounds=1, deep_n=1)
                    elapsed = r.NOW() - t
                    req, reply = res["request_B"], res["reply_B"]
                    assert (req, reply) == refs.pop((query_count, arm))
                    assert res["peak_B"] <= r.LIMIT
                    mode = "full" if res.get("full_n") else "point"
                    c = costs[arm]
                    c.update(
                        request_B=req,
                        reply_B=reply,
                        cpu_ns=elapsed,
                        rounds=res["rounds"],
                    )
                    c[mode] += 1
                    c["peak_B"] = max(c["peak_B"], res["peak_B"])
                    out.writerow(
                        (
                            query_count,
                            row.b,
                            row.txi,
                            row.i,
                            who,
                            arm,
                            req,
                            reply,
                            elapsed,
                            mode,
                            res["rounds"],
                        )
                    )
                query_count += 1
            if edits:
                t = r.NOW()
                book.observe(edits, state)
                book_ns += r.NOW() - t
                t = r.NOW()
                assert len(edits) == 1
                key, value = edits[0]
                prior = state.pages[key[0]].mapping.get(key, 0)
                if prior != value:
                    journal.extend(key)
                    members += value - prior
                roster_ns += r.NOW() - t
                t = r.NOW()
                state.update(edits)
                update_ns += r.NOW() - t
                t = r.NOW()
                pub.update(state, edits)
                pub_ns += r.NOW() - t
                edit_count += 1
    assert not refs and (query_count, len(clients), edit_count) == tuple(
        int(ref[k]) for k in ("queries", "sessions", "edits")
    )
    assert (digest, initial_root, state.root.hex(), roots.hexdigest()) == tuple(
        ref[k]
        for k in (
            "input_sha256",
            "initial_root",
            "final_root",
            "read_root_truth_sha256",
        )
    )
    rows = []
    for arm in ARMS:
        c = costs[arm]
        extra = (
            book_ns
            if arm in old.POLICIES
            else {PICKLE: pub_ns, old.WHOLE: roster_ns}.get(arm, 0)
        )
        rows.append(
            {
                "workload": f"usdc-{split}",
                "rep": rep,
                "arm": arm,
                "bytes": c["request_B"] + c["reply_B"],
                "request_B": c["request_B"],
                "reply_B": c["reply_B"],
                "cpu_ns": c["cpu_ns"],
                "init_ns": c["init_ns"],
                "server_metadata_ns": extra,
                "build_ns": build_ns,
                "update_ns": update_ns,
                "total_ns": c["cpu_ns"] + c["init_ns"] + extra + build_ns + update_ns,
                "peak_B": c["peak_B"],
                "rounds": c["rounds"],
                "point_queries": c["point"],
                "full_queries": c["full"],
                "queries": query_count,
                "sessions": len(clients),
                "edits": edit_count,
                "input_sha256": digest,
                "initial_root": initial_root,
                "final_root": state.root.hex(),
                "read_root_truth_sha256": roots.hexdigest(),
            }
        )
    tmp.replace(path)
    bench.write_csv(OUT / f"usdc-{split}-{rep}.csv", rows)
    print(split, rep, query_count, "matched queries per arm", flush=True)


def summarize():
    rows = []
    for split in SPLITS:
        runs = [
            {v["arm"]: v for v in old.records(OUT / f"usdc-{split}-{rep}.csv")}
            for rep in range(3)
        ]
        for arm in ARMS:
            rec = runs[0][arm]
            B = int(rec["bytes"])
            for k in (
                "bytes",
                "request_B",
                "reply_B",
                "peak_B",
                "rounds",
                "sessions",
                "queries",
                "edits",
                "point_queries",
                "full_queries",
            ):
                assert len({s[arm][k] for s in runs}) == 1
            paired = [
                (int(s["rent"]["total_ns"]) - int(s[arm]["total_ns"])) / 1e6
                for s in runs
            ]
            savings = B - int(runs[0]["rent"]["bytes"])
            rows.append(
                dict(
                    workload=rec["workload"],
                    arm=arm,
                    bytes=B,
                    cpu_s=median(int(s[arm]["total_ns"]) for s in runs) / 1e9,
                    saved_vs_arm_B=savings,
                    saved_vs_arm_pct=100 * savings / B,
                    rent_minus_arm_ms=median(paired),
                    delta_min_ms=min(paired),
                    delta_max_ms=max(paired),
                    **{
                        k: rec[k]
                        for k in (
                            "peak_B",
                            "queries",
                            "sessions",
                            "edits",
                            "rounds",
                            "point_queries",
                            "full_queries",
                        )
                    },
                )
            )
    bench.write_csv(OUT / "usdc-summary.csv", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=(*SPLITS, "summarize"))
    parser.add_argument("--rep", type=int, choices=range(3), default=0)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.split == "summarize":
        summarize()
    else:
        run(args.split, args.rep)
