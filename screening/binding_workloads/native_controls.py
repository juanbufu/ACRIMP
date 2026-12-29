"""All distinct page-admission controls on the complete natural 90-day stream."""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import gzip
import json
from time import sleep
from . import bench, full90, native_full, read_rich, page_session, rival
from screening.daily_binding import auth, replay as r

# Other fixed settings always choose points when each shard group has < 8 keys.
# Check the premise on EVERY frame, including failures, before claiming equivalence.
GROUPS = [
    ("incremental:1", "refetch:1"),
    ("freq_threshold:2", "freq_threshold:8", "freq_threshold:32"),
    ("rent:25", "rent:50", "rent:100"),
    ("q_threshold:2", "second_q:2"),
]


def run(group):
    snapshot = full90.initial()
    t = r.NOW()
    state = auth.State(snapshot)
    index = r.NOW() - t
    del snapshot
    clients = {}
    for name in group:
        if name == "compact-push":
            family, param = "incremental", "1"
        elif name.startswith("mirror"):
            family, param = "points", "65535"
        else:
            family, param = name.split(":")
        t = r.NOW()
        client = read_rich.factory(family, int(param))
        memo = r.NodeMemo(True)
        clients[name] = (client, memo, r.NOW() - t)
    history = {}
    days = []
    n = 0
    calls = 0
    for day in range(90):
        path = native_full.NEW / "decoded" / f"{day:02}-reads.jsonl.gz"
        audit = path.with_name(f"{day:02}-audit.json")
        while not audit.exists():
            sleep(2)
        stats = {name: Counter() for name in group}
        with gzip.open(path, "rt") as f:
            for line in f:
                d = json.loads(line)
                row = r.Row(
                    d["b"],
                    d["txi"],
                    d["i"],
                    d["tx"],
                    d["kind"],
                    tuple(r.address(k) for k in d["q"]),
                    tuple((r.address(k), v) for k, v in d["writes"]),
                    tuple(d["expected"]),
                )
                # Every config with threshold >=8 for current group size is equivalent to points.
                assert 0 < len(row.q) < 8
                calls += 1
                for name in r.round_robin(list(group), calls):
                    c, m, _ = clients[name]
                    fn = {
                        "compact-push": page_session.push,
                        "mirror-zlib": rival.execute_deflate,
                        "mirror-raw": rival.execute_mirror,
                    }.get(name, r.execute)
                    a = fn(row, c, m, state, history)
                    pk = a.pop("peak_cache_B")
                    a.pop("cache_B")
                    if name.startswith("mirror"):
                        a["retries"] = 0
                    elif "retries" not in a:
                        a["retries"] = int(
                            a["request_B"] > r.POS.size + 3 + 20 * len(row.q) + len(r.group(row.q))
                        )
                    stats[name].update(a)
                    stats[name]["peak_B"] = max(stats[name]["peak_B"], pk)
                for field in ("writes", "tentative", "undo"):
                    edits = tuple((r.address(k), v) for k, v in d.get(field, ()))
                    if not edits:
                        continue
                    t = r.NOW()
                    n += int(field == "writes")
                    for s in {k[0] for k, _ in edits}:
                        old = state.shard_root(s)
                        if any(c.roots[s] == old for c, *_ in clients.values()):
                            history[s, old] = state.page(s)
                    state.update(edits)
                    if n % 1024 == 0:
                        live = {
                            (s, root)
                            for c, *_ in clients.values()
                            for s, root in enumerate(c.roots)
                            if root is not None
                        }
                        history = {k: v for k, v in history.items() if k in live}
                    cost = r.NOW() - t
                    for a in stats.values():
                        a["update_ns"] += cost
        counts = json.loads(audit.read_text())
        for name, a in stats.items():
            setup = clients[name][2] if day == 0 else 0
            build = index if day == 0 else 0
            days.append(
                dict(
                    strategy=name,
                    day=day,
                    calls=counts["query_count"],
                    writes=counts["writes"],
                    keys=counts["key_reads"],
                    bytes=a["request_B"] + a["reply_B"],
                    total_ns=build + setup + a["client_ns"] + a["server_ns"] + a["update_ns"],
                    build_ns=build,
                    setup_ns=setup,
                    **a,
                )
            )
        bench.write_csv(full90.OUT / f"native-controls-{group[0].split(':')[0]}.csv", days)
        if day % 15 == 14:
            print(group[0], day + 1, flush=True)
    assert n == 138419


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--page", action="store_true")
    p.add_argument("--mirror", action="store_true")
    args = p.parse_args()
    if args.mirror:
        run(("mirror-zlib", "mirror-raw"))
    elif args.page:
        run(("compact-push",))
    else:
        with ProcessPoolExecutor(len(GROUPS)) as pool:
            list(pool.map(run, GROUPS))
