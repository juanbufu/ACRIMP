"""Project per-query latency from measured timings and bytes on a single serial link."""

import argparse
import csv
import gzip
from collections import defaultdict

import numpy as np

from . import bench
from .paper_pickle_bench import OUT as PREVIOUS

OUT = PREVIOUS.parent / "performance-profile"
LINKS = ((1, 40), (10, 40), (100, 5))


def calculate(window):
    runs = []
    expected = {}
    with (PREVIOUS / "summary.csv").open() as source:
        for row in csv.DictReader(source):
            if row["window"] == window:
                expected[row["arm"]] = (int(row["calls"]), int(row["bytes"]))
    for rep in range(3 if window == "new72h" else 1):
        path = OUT / f"timing-{window}-{rep}.csv.gz"
        measurements = defaultdict(list)
        with gzip.open(path, "rt") as source:
            for r in csv.DictReader(source):
                measurements[r["arm"]].append(
                    (int(r["request_B"]) + int(r["reply_B"]), int(r["wall_ns"]))
                )
        if measurements.keys() != expected.keys():
            raise ValueError(f"incomplete method set in {path}")
        for arm, pairs in measurements.items():
            size, ns = np.asarray(pairs, dtype=np.int64).T
            if (len(size), size.sum()) != expected[arm]:
                raise ValueError(f"{path}: trace mismatch for {arm}")
            for mbps, rtt in LINKS:
                # Both directions are serial; each method in this set uses one RTT.
                transfer_ms = size * (0.008 / mbps)
                local_ms = ns * 1e-6
                end_ms = local_ms + rtt + transfer_ms
                p50, p95, p99 = np.percentile(
                    end_ms, [50, 95, 99], method="inverted_cdf"
                )
                runs.append(
                    {
                        "window": window,
                        "rep": rep,
                        "arm": arm,
                        "mbps": mbps,
                        "rtt_ms": rtt,
                        "calls": len(size),
                        "local_mean_ms": local_ms.mean(),
                        "wire_mean_ms": transfer_ms.mean(),
                        "mean_ms": end_ms.mean(),
                        "p50_ms": p50,
                        "p95_ms": p95,
                        "p99_ms": p99,
                    }
                )
    return runs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("window", choices=["new72h", "original90d"])
    window = parser.parse_args().window
    bench.write_csv(OUT / f"projection-{window}.csv", calculate(window))
