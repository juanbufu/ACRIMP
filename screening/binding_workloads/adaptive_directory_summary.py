"""Pair the full-directory and repair alternatives on exactly the same native calls."""

import csv
from collections import defaultdict

from . import adaptive_directory_bench as b
from . import bench


def main():
    out = []
    all_pairs = []
    for path in sorted(b.OUT.glob("90d-*.csv")):
        if "by-caller" in path.name or path.name == "90d-summary.csv":
            continue
        rows = list(csv.DictReader(path.open()))
        mode = path.name.split("-")[1]
        if mode not in ("shared", "caller"):
            continue
        for row in rows:
            assert int(row["calls"]) == 577552 and int(row["sessions"]) == (
                1 if mode == "shared" else 50
            )
            assert int(row["bytes"]) == int(row["request_B"]) + int(row["reply_B"])
            assert int(row["peak_B"]) <= 1 << 20
            out.append(dict(source=path.name, scope=mode, **row))
        if mode == "shared":
            continue
        groups = defaultdict(dict)
        sub = b.OUT / f"90d-by-caller-{rows[0]['rep']}.csv"
        if not sub.is_file():
            continue
        for row in csv.DictReader(sub.open()):
            groups[row["caller"]][row["arm"]] = (int(row["calls"]), int(row["bytes"]))
        assert len(groups) == 50
        for row in rows:
            arm = row["arm"]
            assert sum(x[arm][0] for x in groups.values()) == 577552
            assert sum(x[arm][1] for x in groups.values()) == int(row["bytes"])
        best = [
            r["arm"]
            for r in rows
            if r["arm"]
            in {
                "fused-compact-leaf",
                "fused-compact-depth1",
                "fused-compact-depth2",
                "fused-compact-depth4",
                "fused-compact-frontier",
                "fused-compact-whole",
            }
        ]
        candidate = "fused-compact-deep"
        if candidate not in next(iter(groups.values())) or len(best) < 3:
            continue
        for who, policies in groups.items():
            fixed = min(best, key=lambda arm: policies[arm][1])
            all_pairs.append(
                {
                    "caller": who,
                    "calls": policies[candidate][0],
                    "adaptive_B": policies[candidate][1],
                    "fixed_arm": fixed,
                    "fixed_B": policies[fixed][1],
                    "saved_B": policies[fixed][1] - policies[candidate][1],
                }
            )
    bench.write_csv(b.OUT / "90d-summary.csv", out)
    if all_pairs:
        bench.write_csv(
            b.OUT / "per-caller-best.csv", sorted(all_pairs, key=lambda r: -r["calls"])
        )


if __name__ == "__main__":
    main()
