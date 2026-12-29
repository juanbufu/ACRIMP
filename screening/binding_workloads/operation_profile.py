"""Count actual Merkle SHA-256 invocations around an unmodified authenticated replay."""

import csv
from collections import Counter, defaultdict
from contextlib import ExitStack
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from screening.daily_binding import auth

from . import adaptive_fused as fused
from . import bench
from . import paper_pickle_bench as replay

OUT = replay.r.ROOT / "results/performance-profile"
PHASES = (
    "server_directory",
    "client_directory_cache",
    "client_directory_verify",
    "client_point",
    "build",
    "writes",
)
SERVER, CACHE, VERIFY, POINT, BUILD, WRITES = range(len(PHASES))


def quantile(histogram, p):
    target = ceil(sum(histogram.values()) * p)
    seen = 0
    for value, n in sorted(histogram.items()):
        seen += n
        if seen >= target:
            return value
    raise ValueError("empty histogram")


def rows(path):
    with path.open() as file:
        return {r["arm"]: r for r in csv.DictReader(file)}


def run():
    original_sha = auth.sha256
    original_mac = fused.digest
    original_execute = fused.execute
    original_clients = replay.clients
    counts = [0] * len(PHASES)
    phase = WRITES
    mac_calls = 0
    arms = {}
    distributions = defaultdict(lambda: defaultdict(Counter))

    def count_sha(*args, **kwargs):
        counts[phase] += 1
        return original_sha(*args, **kwargs)

    def count_mac(*args, **kwargs):
        nonlocal mac_calls
        mac_calls += 1
        return original_mac(*args, **kwargs)

    def during(function, stage):
        def measured(*args, **kwargs):
            nonlocal phase
            previous, phase = phase, stage
            try:
                return function(*args, **kwargs)
            finally:
                phase = previous

        return measured

    def clients(arm, pub):
        client, sender = original_clients(arm, pub)
        arms[id(sender)] = arm
        return client, sender

    def execute(row, client, sender, state, history):
        nonlocal phase
        before, mac_before = counts[:], mac_calls
        phase = SERVER
        try:
            result = original_execute(row, client, sender, state, history)
        finally:
            phase = WRITES
        deltas = [counts[i] - before[i] for i in range(4)]
        dist = distributions[arms[id(sender)]]
        for name, value in zip(PHASES, deltas):
            dist[name][value] += 1
        dist["client_total"][sum(deltas[1:])] += 1
        dist["online_total"][sum(deltas)] += 1
        assert mac_calls - mac_before == 2
        return result

    with TemporaryDirectory() as temporary, ExitStack() as stack:
        for owner, name, replacement in (
            (auth, "sha256", count_sha),
            (auth.State, "__init__", during(auth.State.__init__, BUILD)),
            (fused, "consume", during(fused.consume, CACHE)),
            (auth, "verify_top", during(auth.verify_top, VERIFY)),
            (auth, "recover_points", during(auth.recover_points, POINT)),
            (fused, "digest", count_mac),
            (fused, "execute", execute),
            (replay, "clients", clients),
            (replay, "OUT", Path(temporary)),
        ):
            stack.enter_context(patch.object(owner, name, replacement))
        replay.run("new72h", 0)
        actual = rows(Path(temporary) / "new72h-0.csv")
    reference = rows(replay.OUT / "new72h-0.csv")
    records = []
    histograms = []
    for arm, measurements in distributions.items():
        record = actual[arm]
        for field in (
            "input_sha256",
            "initial_root",
            "final_root",
            "request_B",
            "reply_B",
            "client_peak_B",
            "calls",
            "keys",
            "sessions",
            "edit_groups",
        ):
            assert record[field] == reference[arm][field], (arm, field)
        queries = int(record["calls"])
        assert all(sum(h.values()) == queries for h in measurements.values())
        for stage, hist in measurements.items():
            total = sum(v * n for v, n in hist.items())
            records.append(
                {
                    "arm": arm,
                    "stage": stage,
                    "queries": queries,
                    "total_sha256": total,
                    "mean": total / queries,
                    "p50": quantile(hist, 0.5),
                    "p95": quantile(hist, 0.95),
                    "p99": quantile(hist, 0.99),
                    "max": max(hist),
                    "zero_queries": hist[0],
                }
            )
            histograms.extend(
                {"arm": arm, "stage": stage, "hashes": value, "queries": n}
                for value, n in sorted(hist.items())
            )
    assert mac_calls == sum(2 * int(row["calls"]) for row in actual.values())
    common = []
    for name in ("client_point", "client_directory_verify"):
        values = {r["total_sha256"] for r in records if r["stage"] == name}
        assert len(values) == 1, (name, values)
    for stage, n, events in (
        ("index_build", counts[BUILD], 1),
        ("index_writes", counts[WRITES], int(record["edit_groups"])),
        ("publisher_HMAC_per_arm", queries, queries),
        ("client_HMAC_per_arm", queries, queries),
    ):
        common.append({"stage": stage, "events": events, "operation_count": n})
    OUT.mkdir(parents=True, exist_ok=True)
    bench.write_csv(OUT / "operations-new72h.csv", records)
    bench.write_csv(OUT / "operations-histogram.csv", histograms)
    bench.write_csv(OUT / "operations-common.csv", common)


if __name__ == "__main__":
    run()
