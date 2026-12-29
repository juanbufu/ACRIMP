"""Directly pair the candidate and stronger cache-aware rivals, counting actual round trips."""

from collections import Counter
from functools import partial
from . import bench, full90, native_full, omit, policies, rival, schedules
from .partial import execute_partial
from screening.daily_binding import auth, replay as r

P = ("points", 65535)
CONFIGS = {
    "points": (P, r.execute),
    "signed-mask": (P, execute_partial),
    "mirror": (P, rival.execute_mirror),
    "mirror-ref": (P, rival.execute_ref),
    "mirror-zlib": (P, rival.execute_deflate),
    "omit-q8": (("q_threshold", 8), omit.execute),
    "omit-q2": (("q_threshold", 2), omit.execute),
    "omit-page": (("incremental", 1), partial(omit.execute, reuse=False)),
}


def measure(base, rows, rep):
    t = r.NOW()
    state = auth.State(base)
    history = {(s, state.shard_root(s)): state.page(s) for s in range(256)}
    build = r.NOW() - t
    clients = {}
    for name, (cfg, fn) in CONFIGS.items():
        t = r.NOW()
        cli = policies.make_client(*cfg)
        memo = r.NodeMemo(True)
        clients[name] = (cli, memo, fn, Counter(setup_ns=r.NOW() - t))
    update = 0
    for i, row in enumerate(rows):
        if row.q:
            for name in r.round_robin(list(clients), i + rep):
                cli, memo, fn, acc = clients[name]
                d = fn(row, cli, memo, state, history)
                peak = d.pop("peak_cache_B")
                d.pop("cache_B")
                if name == "points":
                    d["retries"] = int(
                        d["request_B"] > r.POS.size + 3 + 20 * len(row.q) + len(r.group(row.q))
                    )
                acc.update(d)
                acc["peak_B"] = max(acc["peak_B"], peak)
                acc["calls"] += 1
        if row.writes:
            t = r.NOW()
            state.update(row.writes)
            for s in {k[0] for k, _ in row.writes}:
                history[s, state.shard_root(s)] = state.page(s)
            update += r.NOW() - t
    return [
        dict(
            strategy=name,
            bytes=a["request_B"] + a["reply_B"],
            total_ns=build + update + a["setup_ns"] + a["client_ns"] + a["server_ns"],
            build_ns=build,
            update_ns=update,
            rep=rep,
            **a,
        )
        for name, (_, _, _, a) in clients.items()
    ]


def main():
    base, orig = r.inputs()
    _, cont = native_full.continuation(base, orig)
    snapshot = bench.split_state(base, orig)
    schedules_to_run = [("observed-144h", 0, base, orig + cont)]
    for seed in (50921, 63647, 77191):
        rows, _ = bench.schedule_inputs(base, orig, "q32-s8-r75", seed, 8, False)
        schedules_to_run.append(("original-positive", seed, snapshot, rows))
    out = []
    for name, seed, start, rows in schedules_to_run:
        for rep in range(5):
            for result in measure(start, rows, rep):
                result.update(window=name, seed=seed)
                out.append(result)
        bench.write_csv(full90.OUT / "short-strong.csv", out)
        print(name, seed, flush=True)


if __name__ == "__main__":
    main()
