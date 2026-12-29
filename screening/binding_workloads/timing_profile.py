"""Per-query timing of the frozen remote protocols on the complete native traces."""

import argparse
import csv
import gzip
import json
from collections import Counter
from hashlib import sha256
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

import numpy as np

from screening.daily_binding import replay as r

from . import adaptive_fused, bench, full90, pickle_port
from . import paper_pickle_bench as experiment
from .adaptive_directory_bench import ServingState

OUT = r.ROOT / "results/performance-profile"
METRICS = (
    "wall_ns",
    "client_ns",
    "server_ns",
    "request_cpu_ns",
    "verify_cpu_ns",
    "subscribe_cpu_ns",
    "proof_server_ns",
    "online_cpu_ns",
    "request_B",
    "reply_B",
)


def profile(window, rep):
    with (experiment.OUT / f"{window}-0.csv").open() as f:
        baseline = {row["arm"]: row for row in csv.DictReader(f)}
    arms = tuple(baseline)
    oracle = next(iter(baseline.values()))
    n = int(oracle["calls"])
    values = {arm: np.empty((n, len(METRICS)), dtype=np.int64) for arm in arms}
    totals = {arm: Counter() for arm in arms}
    if window == "original90d":
        initial = full90.initial()
    else:
        with gzip.open(experiment.HOLDOUT / "initial.json.gz", "rt") as f:
            initial = {r.address(k): v for k, v in json.load(f).items()}
    start = process_time_ns()
    state = ServingState(initial)
    build_ns = process_time_ns() - start
    assert state.root.hex() == oracle["initial_root"]
    start = process_time_ns()
    publisher = pickle_port.Publisher()
    totals["pickle-demand"]["setup_ns"] = process_time_ns() - start
    clients = {}
    counts = Counter()
    stamps = []

    def mark():
        now = process_time_ns()
        stamps.append(now)
        return now

    tag = f"timing-{window}-{rep}"
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / (tag + ".csv.gz")
    tmp = path.with_suffix(".tmp")
    digest = sha256()
    with (
        gzip.open(tmp, "wt", compresslevel=1, newline="") as f,
        patch.object(r, "NOW", mark),
    ):
        writer = csv.writer(f)
        writer.writerow(
            ("query_id", "block", "tx_index", "call_index", "caller", "arm", *METRICS)
        )
        for i, (row, who, edits) in enumerate(experiment.input_rows(window)):
            digest.update(
                row.version() + r.address(who) + bytes([len(row.q)]) + b"".join(row.q)
            )
            for edit in edits:
                digest.update(bytes([len(edit)]))
                for key, val in edit:
                    digest.update(key + val.to_bytes(8, "big"))
            digest.update(b"\x00")
            if who not in clients:
                clients[who] = {}
                for arm in arms:
                    start = process_time_ns()
                    clients[who][arm] = experiment.clients(arm, publisher)
                    totals[arm]["setup_ns"] += process_time_ns() - start
            for arm in r.round_robin(arms, i + rep):
                client, sender = clients[who][arm]
                stamps.clear()
                wall_start = perf_counter_ns()
                start = process_time_ns()
                state.sender = sender
                sender.state = state
                client.memo.begin(row.q)
                ready = process_time_ns()
                subscription = 0
                if arm == "pickle-demand":
                    publisher.subscribe(
                        who, tuple(sorted({key[0] for key in row.q})), state
                    )
                    subscription = process_time_ns() - ready
                result = adaptive_fused.execute(row, client, sender, state, {})
                wall = perf_counter_ns() - wall_start
                first, received, sent, end = stamps
                request_cpu = ready - start + received - first
                verify_cpu = end - sent
                client_cpu = request_cpu + verify_cpu
                proof_cpu = result["server_ns"]
                server_cpu = subscription + proof_cpu
                metrics = (
                    wall,
                    client_cpu,
                    server_cpu,
                    request_cpu,
                    verify_cpu,
                    subscription,
                    proof_cpu,
                    client_cpu + server_cpu,
                    result["request_B"],
                    result["reply_B"],
                )
                writer.writerow((i, row.b, row.txi, row.i, who, arm, *metrics))
                values[arm][i] = metrics
                totals[arm]["peak_B"] = max(totals[arm]["peak_B"], client.peak)
            for edit in edits:
                start = process_time_ns()
                state.update(edit)
                updated = process_time_ns()
                publisher.update(state, edit)
                totals["pickle-demand"]["publisher_update_ns"] += (
                    process_time_ns() - updated
                )
                counts["index_update_ns"] += updated - start
                counts["edit_groups"] += 1
            if (i + 1) % 100000 == 0:
                print(window, rep, i + 1, flush=True)
    assert i + 1 == n
    assert (
        state.root.hex() == oracle["final_root"]
        and digest.hexdigest() == oracle["input_sha256"]
    )
    assert counts["edit_groups"] == int(oracle["edit_groups"])
    summary = []
    for arm, data in values.items():
        sum_fields = dict(zip(METRICS, map(int, data.sum(axis=0)), strict=True))
        assert all(
            sum_fields[k] == int(baseline[arm][k]) for k in ("request_B", "reply_B")
        )
        assert totals[arm]["peak_B"] == int(baseline[arm]["client_peak_B"]) <= r.LIMIT
        for j, metric in enumerate(METRICS):
            p50, p95, p99 = np.percentile(
                data[:, j], (50, 95, 99), method="inverted_cdf"
            )
            summary.append(
                {
                    "window": window,
                    "rep": rep,
                    "arm": arm,
                    "metric": metric,
                    "n": n,
                    "total": sum_fields[metric],
                    "p50": int(p50),
                    "p95": int(p95),
                    "p99": int(p99),
                }
            )
    bench.write_csv(OUT / (tag + "-quantiles.csv"), summary)
    costs = [
        {
            "arm": arm,
            "rep": rep,
            "window": window,
            "init_cpu_ns": build_ns,
            "setup_cpu_ns": totals[arm]["setup_ns"],
            "index_update_ns": counts["index_update_ns"],
            "publisher_update_ns": totals[arm]["publisher_update_ns"],
            "edit_groups": counts["edit_groups"],
            "peak_B": totals[arm]["peak_B"],
            "root": state.root.hex(),
            "input_sha256": digest.hexdigest(),
        }
        for arm in arms
    ]
    bench.write_csv(OUT / (tag + "-maintenance.csv"), costs)
    tmp.replace(path)
    print(path, flush=True)


def summarize():
    """Take the median of complete run statistics, never pool the three repetitions."""
    groups = {}
    for path in sorted(OUT.glob("timing-*-quantiles.csv")):
        with path.open() as f:
            for row in csv.DictReader(f):
                key = row["window"], row["arm"], row["metric"]
                groups.setdefault(key, []).append(row)
    summary = []
    for (window, arm, metric), rows in groups.items():
        if window == "new72h":
            assert {int(row["rep"]) for row in rows} == {0, 1, 2}
        record = {
            "window": window,
            "arm": arm,
            "metric": metric,
            "repeats": len(rows),
            "n": rows[0]["n"],
        }
        for stat in ("total", "mean", "p50", "p95", "p99"):
            series = [
                float(row["total"]) / int(row["n"])
                if stat == "mean"
                else int(row[stat])
                for row in rows
            ]
            record[stat] = float(np.median(series))
            record[stat + "_min"] = min(series)
            record[stat + "_max"] = max(series)
        summary.append(record)
    bench.write_csv(OUT / "timing-summary.csv", summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("window", choices=("original90d", "new72h", "summarize"))
    p.add_argument("--rep", type=int, default=0)
    args = p.parse_args()
    if args.window == "summarize":
        summarize()
    else:
        profile(args.window, args.rep)
