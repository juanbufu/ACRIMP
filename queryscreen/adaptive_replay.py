"""Policy replay over verified cold/warm messages (library functions only)."""
import csv
import math
import statistics
import time
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from queryscreen.adaptive_rule import METHODS, choose

OUT = Path(__file__).resolve().parents[1] / "results/adaptive-query"
RATES = (1, 4, 12)
POLICIES = (*METHODS, "analytic", "empirical", "oracle")
COSTS = ("total_bytes", "decision_ms", "setup_source_ms", "setup_method_ms",
         "setup_query_ms", "server_ms", "client_ms", "total_cpu_ms")


def read_cells(file):
    splits = {"train": {}, "test": {}}
    with file.open() as stream:
        for row in csv.DictReader(stream):
            source = splits[row["split"]].setdefault((row["day"], row["window"]), {})
            cell = source.setdefault(int(row["bin"]), {})
            method = row["method"]
            cached = bool(int(row["cached"]))
            if (method, cached) in cell:
                raise ValueError("duplicate measurement, aggregate repeated timings first")
            cell[method, cached] = row
    for sources in splits.values():
        if not sources:
            raise ValueError("missing training or test sources")
        for cells in sources.values():
            if set(cells) != set(range(4)):
                raise ValueError("incomplete roster bins")
            for cell in cells.values():
                required = {(m, warm) for m in METHODS for warm in (False, True)
                            if m != "boundary" or not warm}
                if not required.issubset(cell):
                    raise ValueError("incomplete cold/warm comparisons")
                if len({(r['q'], r['n']) for r in cell.values()}) != 1:
                    raise ValueError("unmatched source/roster counts")
    return splits


def next_cache(cached, action):
    return cached if action == "boundary" else action


def measured(cell, cached, action):
    return cell[action, action != "boundary" and action == cached]


def oracle_plan(sequence, methods=METHODS):
    """Exact finite-horizon wire optimum over the same one-directory client slot."""
    @lru_cache(maxsize=None)
    def solve(i, cached):
        if i == len(sequence):
            return 0, ()
        best_bytes = math.inf
        best_actions = ()
        for method in methods:
            future_bytes, future_actions = solve(i + 1, next_cache(cached, method))
            cost = int(measured(sequence[i], cached, method)["total_bytes"]) + future_bytes
            if cost < best_bytes:
                best_bytes = cost
                best_actions = (method,) + future_actions
        return best_bytes, best_actions
    return solve(0, None)


def counts(cell):
    row = cell["boundary", False]
    return int(row["n"]), int(row["q"])


def empirical_action(train, n, q, cached):
    ln, lq = math.log(n), math.log(q)
    cell = min(train, key=lambda item: (item[0] - ln)**2 + (item[1] - lq)**2)[2]
    return min(METHODS, key=lambda action: int(measured(cell, cached, action)["total_bytes"]))


def replay(splits):
    train = [(math.log(n), math.log(q), cell)
             for cells in splits["train"].values() for cell in cells.values()
             for n, q in [counts(cell)]]
    rows = []
    for (day, window), cells in splits["test"].items():
        for rate in RATES:
            for client in range(4):
                bins = [(client + i) % 4 for i in range(rate)]
                sequence = [cells[b] for b in bins]
                optimum, plan = oracle_plan(sequence)
                for policy in POLICIES:
                    cached = None
                    built = set()
                    episode_bytes = 0
                    for i, (size, cell) in enumerate(zip(bins, sequence)):
                        n, q = counts(cell)
                        decision_ms = 0.0
                        if policy in ("analytic", "empirical"):
                            start = time.process_time_ns()
                            if policy == "analytic":
                                action = choose(n, q, (cached,) if cached else ())
                            else:
                                action = empirical_action(train, n, q, cached)
                            decision_ms = (time.process_time_ns() - start) / 1_000_000
                        else:
                            action = plan[i] if policy == "oracle" else policy
                        source = measured(cell, cached, action)
                        transfer = int(source["total_bytes"])
                        episode_bytes += transfer
                        stages = {
                            "decision_ms": decision_ms,
                            "setup_source_ms": float(source["setup_source_ms"]) if i == 0 else 0.0,
                            "setup_method_ms": float(source["setup_method_ms"]) if action not in built else 0.0,
                            "setup_query_ms": float(source["setup_query_ms"]),
                            "server_ms": float(source["server_ms"]), "client_ms": float(source["client_ms"]),
                        }
                        rows.append(dict(policy=policy, day=day, window=window, rate=rate, client=client,
                                         step=i, bin=size, n=n, q=q, action=action, cache_before=cached,
                                         warmed=int(action == cached and action != "boundary"),
                                         first_build=int(action not in built), total_bytes=transfer,
                                         **stages, total_cpu_ms=sum(stages.values())))
                        cached = next_cache(cached, action)
                        built.add(action)
                    if episode_bytes < optimum or (policy == "oracle" and episode_bytes != optimum):
                        raise AssertionError("one-slot offline lower bound violated")
    return rows


def write_csv(file, rows):
    with file.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        for dim in ("all", "day", "window", "bin"):
            value = "" if dim == "all" else row[dim]
            groups[row["policy"], dim, value, row["rate"]].append(row)
    table = []
    by_rate = defaultdict(list)
    for (policy, dimension, value, rate), observations in groups.items():
        means = {k: statistics.mean(r[k] for r in observations) for k in COSTS}
        desc = dict(policy=policy, dimension=dimension, value=value, rate=rate,
                    requests=len(observations), **means)
        table.append(desc)
        by_rate[policy, dimension, value].append(desc)
    for (policy, dimension, value), rates in by_rate.items():
        assert {r["rate"] for r in rates} == set(RATES)
        table.append(dict(policy=policy, dimension=dimension, value=value, rate="equal",
                          requests=sum(r["requests"] for r in rates),
                          **{k: statistics.mean(r[k] for r in rates) for k in COSTS}))
    overall = {r["policy"]: {k: r[k] for k in COSTS} for r in table
               if r["dimension"] == "all" and r["rate"] == "equal"}
    best = min(METHODS, key=lambda m: overall[m]["total_bytes"])
    return table, dict(rates=RATES, equal_rate_means=overall, best_fixed=best,
                       analytic_reduction_vs_best_fixed=1-overall['analytic']['total_bytes']/overall[best]['total_bytes'],
                       empirical_reduction_vs_best_fixed=1-overall['empirical']['total_bytes']/overall[best]['total_bytes'],
                       cpu_note="Oracle row is the cost of its chosen path. Oracle planning is offline and excluded. Fixed planning is zero. Training calibration is offline and excluded.")
