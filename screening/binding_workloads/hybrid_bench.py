"""Chronological, paired real-trace benchmark for the two-level policy."""

import argparse
import csv
import gzip
import json
from collections import Counter, defaultdict
from hashlib import sha256
from statistics import median
from unittest.mock import patch

from screening.daily_binding import replay as r

from . import adaptive_fused, bench, independent_replay
from . import paper_pickle_bench as frozen
from . import roster_confirmation as roster
from .adaptive_directory_bench import ServingState

OUT = r.ROOT / "results/hybrid-policy"
FAR = "farcaster"
WORKLOADS = (FAR, "usdc-caller", "usdc-payer")
DEEP, WHOLE = "compact-deep", "full-roster-delta"
POLICIES = ("capacity", "count", "rent")
EVENT_COUNTS = (
    "rounds",
    "deep_n",
    "full_n",
    "snapshot_n",
    "delta_n",
    "unchanged_n",
    "enter_n",
    "exit_n",
    "control_B",
)


def records(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def data(name):
    if name == FAR:
        with gzip.open(frozen.HOLDOUT / "initial.json.gz", "rt") as src:
            initial = {r.address(k): v for k, v in json.load(src).items()}
        return initial, frozen.input_rows("new72h"), r.DOMAIN, ""
    initial, events, digest = independent_replay.read_inputs()
    trace = (
        (row, caller if name == "usdc-caller" else payer, (edit,) if edit else ())
        for row, caller, payer, edit in events
    )
    return initial, trace, independent_replay.DOMAIN, digest


def fixed_query(arm, bag, row, state, journal, members, domain):
    if arm == DEEP:
        client, sender = bag
        state.sender = sender
        sender.state = state
        client.memo.begin(row.q)
        result = adaptive_fused.execute(row, client, sender, state, {})
        result.update(deep_n=1, rounds=1, peak_B=client.peak)
        return result
    client, cursor = bag
    result, mode, _ = roster.exchange(
        row, client, cursor, journal, state, members, domain
    )
    bag[1] = len(journal)
    result[{"F": "snapshot_n", "U": "unchanged_n", "D": "delta_n"}[mode]] = 1
    result["full_n"] = 1
    result.update(rounds=1, peak_B=client.peak)
    return result


def run(workload, rep):
    from .hybrid_engine import PriceBook, Session

    initial, events, domain, digest = data(workload)
    boolean = workload != FAR
    arms = (DEEP, WHOLE, *POLICIES) if boolean else (DEEP, *POLICIES)
    if not boolean:
        # Even the unauthenticated fixed-width addresses alone exceed the budget.
        assert len(initial) * 20 > r.LIMIT
    start = r.NOW()
    state = ServingState(initial)
    build_ns = r.NOW() - start
    initial_root = state.root.hex()
    start = r.NOW()
    book = PriceBook(initial, boolean)
    book_ns = r.NOW() - start
    start = r.NOW()
    members, journal = len(initial), bytearray()
    roster_ns = r.NOW() - start
    updates = groups = reads = keys = 0
    totals = {a: Counter() for a in arms}
    by_session = defaultdict(Counter)
    clients = {}
    auth_digest, far_digest = sha256(), sha256()
    path = OUT / f"{workload}-{rep}-queries.csv.gz"
    tmp = path.with_suffix(".tmp")
    with (
        patch.object(r, "DOMAIN", domain),
        gzip.open(tmp, "wt", compresslevel=1, newline="") as f,
    ):
        out = csv.writer(f)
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
                *EVENT_COUNTS,
            )
        )
        for row, who, edits in events:
            if row.q:
                assert (
                    tuple(state.pages[k[0]].mapping.get(k, 0) for k in row.q)
                    == row.truth
                )
                auth_digest.update(row.version() + state.root + b"".join(row.q))
                auth_digest.update(b"".join(v.to_bytes(8, "big") for v in row.truth))
                keys += len(row.q)
                if workload == FAR:
                    far_digest.update(
                        row.version()
                        + r.address(who)
                        + bytes([len(row.q)])
                        + b"".join(row.q)
                    )
                if who not in clients:
                    bag = clients[who] = {}
                    for arm in arms:
                        t = r.NOW()
                        if arm == DEEP:
                            bag[arm] = frozen.clients(DEEP, None)
                        elif arm == WHOLE:
                            bag[arm] = [roster.Client(), None]
                        else:
                            bag[arm] = Session(arm, limit=r.LIMIT)
                        totals[arm]["session_init_ns"] += r.NOW() - t
                bag = clients[who]
                offset = (reads + rep) % len(arms)
                for arm in arms[offset:] + arms[:offset]:
                    t = r.NOW()
                    if arm in POLICIES:
                        res = bag[arm].query(row, state, book, domain)
                    else:
                        res = fixed_query(
                            arm, bag[arm], row, state, journal, members, domain
                        )
                    elapsed = r.NOW() - t
                    peak = res["peak_B"]
                    assert peak <= r.LIMIT
                    counts = {k: res.get(k, 0) for k in EVENT_COUNTS}
                    assert counts["deep_n"] + counts["full_n"] == 1
                    assert (
                        sum(counts[k] for k in ("snapshot_n", "delta_n", "unchanged_n"))
                        == counts["full_n"]
                    )
                    req, reply = res["request_B"], res["reply_B"]
                    counts.update(
                        request_B=req, reply_B=reply, cpu_ns=elapsed, queries=1
                    )
                    for acc in (totals[arm], by_session[who, arm]):
                        acc.update(counts)
                        acc["peak_B"] = max(peak, acc["peak_B"])
                    out.writerow(
                        (
                            reads,
                            row.b,
                            row.txi,
                            row.i,
                            who,
                            arm,
                            req,
                            reply,
                            elapsed,
                            *(counts[k] for k in EVENT_COUNTS),
                        )
                    )
                reads += 1
            for edit in edits:
                if workload == FAR:
                    far_digest.update(bytes([len(edit)]))
                    for k, v in edit:
                        far_digest.update(k + v.to_bytes(8, "big"))
                t = r.NOW()
                book.observe(edit, state)
                book_ns += r.NOW() - t
                if boolean:
                    t = r.NOW()
                    for k, v in edit:
                        # Independent USDC input guarantees one update per administration event.
                        assert len(edit) == 1
                        old = state.pages[k[0]].mapping.get(k, 0)
                        if old != v:
                            members += v - old
                            journal.extend(k)
                    roster_ns += r.NOW() - t
                t = r.NOW()
                state.update(edit)
                updates += r.NOW() - t
                groups += 1
            if workload == FAR:
                far_digest.update(b"\0")
    if workload == FAR:
        digest = far_digest.hexdigest()
        reference = next(
            row for row in records(frozen.OUT / "new72h-0.csv") if row["arm"] == DEEP
        )
    else:
        reference = records(independent_replay.OUT / f"{workload.split('-')[1]}-0.csv")[
            0
        ]
    assert (digest, initial_root, state.root.hex()) == tuple(
        reference[k] for k in ("input_sha256", "initial_root", "final_root")
    )
    assert (reads, len(clients), groups) == tuple(
        int(reference[k]) for k in ("calls", "sessions", "edit_groups")
    )
    tmp.replace(path)
    run_rows = []
    for arm in arms:
        acc = totals[arm]
        specific = book_ns if arm in POLICIES else (roster_ns if arm == WHOLE else 0)
        run_rows.append(
            dict(
                workload=workload,
                rep=rep,
                arm=arm,
                bytes=acc["request_B"] + acc["reply_B"],
                **acc,
                sessions=len(clients),
                keys=keys,
                edits=groups,
                build_ns=build_ns,
                update_ns=updates,
                policy_setup_and_writes_ns=specific,
                total_ns=acc["cpu_ns"]
                + acc["session_init_ns"]
                + build_ns
                + updates
                + specific,
                input_sha256=digest,
                initial_root=initial_root,
                final_root=state.root.hex(),
                read_root_truth_sha256=auth_digest.hexdigest(),
            )
        )
    bench.write_csv(OUT / f"{workload}-{rep}.csv", run_rows)
    bench.write_csv(
        OUT / f"{workload}-{rep}-sessions.csv",
        [
            dict(session=who, arm=arm, bytes=a["request_B"] + a["reply_B"], **a)
            for (who, arm), a in by_session.items()
        ],
    )
    print(workload, rep, [(row["arm"], row["bytes"]) for row in run_rows], flush=True)


def frozen_wire(workload, rep):
    if workload == FAR:
        ref = r.ROOT / f"results/performance-profile/timing-new72h-{rep}.csv.gz"
        cols = ("block", "tx_index", "call_index", "caller")
    else:
        ref = roster.OUT / f"{workload.split('-')[1]}-{rep}-queries.csv.gz"
        cols = ("b", "txi", "i", "session")
    with gzip.open(ref, "rt") as f:
        wire = {}
        for row in csv.DictReader(f):
            if row["arm"] in (DEEP, WHOLE):
                key = (*(row[c] for c in cols), row["arm"])
                assert key not in wire
                wire[key] = int(row["request_B"]), int(row["reply_B"])
    return wire


def summarize():
    output, checks = [], []
    for workload in WORKLOADS:
        runs = defaultdict(list)
        first_wire = None
        first_transitions = None
        for rep in range(3):
            oracle = frozen_wire(workload, rep)
            count = len(oracle)
            measured = {}
            previous_mode = {}
            transitions = defaultdict(Counter)
            with gzip.open(OUT / f"{workload}-{rep}-queries.csv.gz", "rt") as f:
                for row in csv.DictReader(f):
                    key = tuple(row[k] for k in ("block", "txi", "i", "session", "arm"))
                    data = (int(row["request_B"]), int(row["reply_B"]))
                    if row["arm"] in (DEEP, WHOLE):
                        assert oracle.pop(key) == data
                    assert key not in measured
                    measured[key] = data
                    arm, session = row["arm"], row["session"]
                    mode = "deep" if int(row["deep_n"]) else "full"
                    previous = previous_mode.get((arm, session))
                    if previous is None:
                        transitions[arm][f"initial_{mode}"] += 1
                    elif mode != previous:
                        transitions[arm][f"{previous}_to_{mode}"] += 1
                    previous_mode[arm, session] = mode
            assert not oracle
            if first_wire is None:
                first_wire = measured
                first_transitions = transitions
            else:
                assert measured == first_wire
                assert transitions == first_transitions
            for rec in records(OUT / f"{workload}-{rep}.csv"):
                runs[rec["arm"]].append(rec)
            checks.append(
                {
                    "workload": workload,
                    "rep": rep,
                    "matched_fixed_queries": count,
                    "checked_queries": len(measured),
                }
            )
        reference = min(
            (a for a in runs if a in (DEEP, WHOLE)),
            key=lambda a: int(runs[a][0]["bytes"]),
        )
        assert (
            len({x["read_root_truth_sha256"] for reps in runs.values() for x in reps})
            == 1
        )
        for arm, reps in runs.items():
            row = reps[0]
            fields = (
                "bytes",
                "request_B",
                "reply_B",
                "queries",
                "sessions",
                "keys",
                "edits",
                "peak_B",
                *EVENT_COUNTS,
            )
            assert all(len({x[k] for x in reps}) == 1 for k in fields)
            basebytes = int(runs[reference][0]["bytes"])
            output.append(
                dict(
                    workload=workload,
                    arm=arm,
                    **{k: int(row[k]) for k in fields},
                    **{
                        k: first_transitions[arm][k]
                        for k in (
                            "initial_deep",
                            "initial_full",
                            "deep_to_full",
                            "full_to_deep",
                        )
                    },
                    best_fixed=reference,
                    extra_B=int(row["bytes"]) - basebytes,
                    extra_pct=(int(row["bytes"]) / basebytes - 1) * 100,
                    cpu_s=median(int(x["total_ns"]) for x in reps) / 1e9,
                    cpu_minus_best_s=median(
                        int(x["total_ns"]) - int(ref["total_ns"])
                        for x, ref in zip(reps, runs[reference], strict=True)
                    )
                    / 1e9,
                )
            )
    bench.write_csv(OUT / "summary.csv", output)
    bench.write_csv(OUT / "checks.csv", checks)
    print(
        "Verified",
        sum(v["checked_queries"] for v in checks),
        "queries;",
        sum(v["matched_fixed_queries"] for v in checks),
        "fixed matched.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workload", choices=(*WORKLOADS, "summarize"))
    parser.add_argument("--rep", type=int, choices=range(3), default=0)
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    if args.workload == "summarize":
        summarize()
    else:
        run(args.workload, args.rep)
