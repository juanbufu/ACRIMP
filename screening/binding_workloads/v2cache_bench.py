"""Run the three complete 72h traces with interleaved V²FS-style and local controls."""

from collections import Counter
from hashlib import sha256
from unittest.mock import patch

from screening.daily_binding import auth
from screening.daily_binding import replay as r

from . import bench, omit, page_session, policies, rival, schedules, v2cache

OUT = r.ROOT / "results/v2cache"


def compare(initial, rows, name, seed, literature_only=False):
    t = r.NOW()
    state = auth.State(initial)
    build = r.NOW() - t
    configs = [
        ("v2-path", v2cache.PageCache, v2cache.run),
        ("q32", lambda: policies.WorkloadClient("q_threshold", 32), omit.execute),
        (
            "short-ref",
            lambda: policies.WorkloadClient("points", 65535),
            rival.execute_ref,
        ),
        (
            "page-push",
            lambda: policies.WorkloadClient("incremental", 1),
            page_session.push,
        ),
    ]
    if literature_only:
        configs = configs[:1]
    trace_id = sha256()
    sessions, stats = {}, {}
    for strategy, factory, fn in configs:
        t = r.NOW()
        client, memo = factory(), r.NodeMemo(True)
        sessions[strategy] = client, memo, fn
        stats[strategy] = Counter(setup_ns=r.NOW() - t, index_init_ns=build)
    history = {}
    for i, row in enumerate(rows):
        trace_id.update(row.version() + r.U16.pack(len(row.q)) + b"".join(row.q))
        for arm in r.round_robin(list(sessions), i):
            client, memo, fn = sessions[arm]
            out = fn(row, client, memo, state, history)
            peak = out.pop("peak_cache_B")
            out.pop("cache_B", None)
            stats[arm].update(out)
            stats[arm]["calls"] += 1
            stats[arm]["peak_B"] = max(stats[arm]["peak_B"], peak)
        if row.writes:
            for p in {k[0] for k, _ in row.writes}:
                old = state.shard_root(p)
                t = r.NOW()
                history[p, old] = state.page(p)
                delta = r.NOW() - t
                for arm in ("q32", "page-push"):
                    if arm in stats:
                        stats[arm]["history_ns"] += delta
            t = r.NOW()
            state.update(row.writes)
            delta = r.NOW() - t
            for acc in stats.values():
                acc.update(writes=1, update_ns=delta)
    results = []
    for arm, acc in stats.items():
        assert acc["calls"] == 2012 and acc["writes"] == 290
        results.append(
            dict(
                workload=name,
                seed=seed,
                arm=arm,
                query_sha256=trace_id.hexdigest(),
                bytes=acc["request_B"] + acc["reply_B"],
                total_ns=sum(
                    acc[x]
                    for x in (
                        "setup_ns",
                        "index_init_ns",
                        "history_ns",
                        "update_ns",
                        "client_ns",
                        "server_ns",
                    )
                ),
                **acc,
            )
        )
    return results


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=41)
    p.add_argument(
        "--admission", action="store_true", help="match admission experiment cases"
    )
    args = p.parse_args()
    base, rows = r.inputs()
    results = []
    names = (
        ("observed", "mixed16", "q32-s8-r75", "changing")
        if args.admission
        else ("observed", "mixed16", "q32-s8-r75")
    )
    for name in names:
        if name == "observed":
            trace = rows
        elif name == "changing":
            from .adaptive_admission import Changing

            with patch.object(schedules, "AddressSampler", Changing):
                trace = schedules.make_matched_schedule(
                    base, rows, "q32-s8-r0", args.seed
                )
        else:
            trace = schedules.make_matched_schedule(base, rows, name, args.seed)
        records = compare(base, trace, name, args.seed, args.admission)
        results.extend(records)
        bench.write_csv(OUT / f"72h-{args.seed}.csv", results)
        print(name, [(x["arm"], x["bytes"]) for x in records], flush=True)
