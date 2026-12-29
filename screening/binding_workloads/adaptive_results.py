"""Check exact totals and rank every comparable policy on its own complete trace."""

import csv
from collections import defaultdict
from itertools import groupby

from . import adaptive_holdout as h
from . import bench


def summarize():
    traces = defaultdict(dict)
    for path in sorted(h.OUT.glob("replay-*.csv")):
        with path.open() as f:
            rows = list(csv.DictReader(f))
        for arm, it in groupby(
            sorted(rows, key=lambda row: row["arm"]), key=lambda row: row["arm"]
        ):
            periods = sorted(it, key=lambda r: int(r["period"]))
            assert [int(r["period"]) for r in periods] == [1, 2, 3]
            assert len({r["digest"] for r in periods}) == 1

            def total(field, periods=periods):
                return sum(int(r.get(field) or 0) for r in periods)

            assert total("calls") == 17302 and total("changes") == 138419
            assert total("bytes") == total("request_B") + total("reply_B")
            assert total("keys") == int(periods[0]["items"])
            assert all(int(r["peak_B"]) <= 1 << 20 for r in periods)
            key = (int(periods[0]["seed"]), periods[0].get("workload", "random"))
            record = {
                "seed": key[0],
                "workload": key[1],
                "arm": arm,
                "source": path.name,
                "digest": periods[0]["digest"],
                "calls": total("calls"),
                "keys": total("keys"),
                "bytes": total("bytes"),
                "request_B": total("request_B"),
                "reply_B": total("reply_B"),
                "client_s": total("client_ns") / 1e9,
                "server_s": total("server_ns") / 1e9,
                "online_s": (total("client_ns") + total("server_ns")) / 1e9,
                "total_s": total("total_ns") / 1e9,
                "retries": total("retries"),
                "peak_B": max(int(r["peak_B"]) for r in periods),
                "pages": total("pages"),
                "patches": total("patches"),
                "first30_B": int(periods[0]["bytes"]),
                "middle30_B": int(periods[1]["bytes"]),
                "last30_B": int(periods[2]["bytes"]),
            }
            if arm in traces[key]:
                previous = traces[key][arm]
                for k in ("bytes", "pages", "digest", "retries"):
                    assert previous[k] == record[k], (key, arm, k)
            else:
                traces[key][arm] = record
    ranking = []
    for key, arms in traces.items():
        assert len({r["digest"] for r in arms.values()}) == 1
        best = min(r["bytes"] for r in arms.values())
        for r in sorted(arms.values(), key=lambda z: z["bytes"]):
            ranking.append(dict(**r, excess_to_best_pct=100 * (r["bytes"] / best - 1)))
    bench.write_csv(h.OUT / "all-policies.csv", ranking)
    return ranking


if __name__ == "__main__":
    for key, rows in groupby(summarize(), key=lambda r: (r["seed"], r["workload"])):
        table = list(rows)
        print(key, len(table), [(r["arm"], r["bytes"]) for r in table[:4]])
