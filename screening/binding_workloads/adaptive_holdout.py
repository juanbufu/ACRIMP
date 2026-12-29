"""Fixed, unrevealed phase schedule, run on the complete 90-day sequence of writes."""

import argparse
import random
from collections import Counter
from hashlib import sha256

from screening.daily_binding import auth
from screening.daily_binding import replay as r

from . import adaptive_admission as admission
from . import adaptive_cohort as cohort
from . import adaptive_cost as cost
from . import adaptive_overlap as overlap
from . import bench, full90, schedules

SEED = 614207
OUT = r.ROOT / "results/adaptive-holdout"


class PhaseSampler(schedules.AddressSampler):
    def __init__(self, mapping, seed=SEED):
        super().__init__(mapping, seed)
        self.phase_rng = random.Random(f"phase:{seed}")
        self.left = 0
        self.phase = 0

    def draw_phase(self):
        rng = self.phase_rng
        if not self.left:
            self.phase += 1
            self.left = rng.randint(8, 96)
            self.batch = rng.choice((8, 16, 32, 64))
            self.width = min(self.batch, rng.choice((1, 2, 4, 8, 16, 32)))
            self.local = rng.choice((0, 0.25, 0.5, 0.75, 1))
            self.pool = rng.sample(range(256), 32)
        self.left -= 1
        return self.draw("q32-s1-r0")

    def prefix_counts(self, size, spread, rotated, index):
        pool = self.pool if self.phase_rng.random() < self.local else range(256)
        selected = self.phase_rng.sample(pool, self.width)
        return {s: self.batch // self.width for s in selected}


CONFIGS = {**admission.CONFIGS, "q64": ("q_threshold", 64)}


def run(arms, label, seed=SEED, workload="random"):
    mapping = full90.initial()
    sampler = (
        PhaseSampler(mapping, seed)
        if workload == "random"
        else admission.Drift(mapping, seed)
    )
    t = r.NOW()
    state = auth.State(mapping)
    build = r.NOW() - t
    clients = {}
    setup = {}
    for name in arms:
        t = r.NOW()
        if name in cohort.MODES:
            client = cohort.Cohort(name)
        elif name in cost.MODES:
            client = cost.Cost(name)
        elif name in overlap.MODES:
            client = overlap.Overlap(name)
        else:
            client = admission.factory(*CONFIGS[name])
        clients[name] = (client, r.NodeMemo(True))
        setup[name] = r.NOW() - t
    history = {}
    query_hash = sha256()
    groups = {}
    calls = items = 0
    for step, row in enumerate(full90.updates(), 1):
        period = 1 + (row.b - full90.FIRST) // (30 * 43200)
        counters = groups.setdefault(period, {name: Counter() for name in arms})
        if step % 8 == 0:
            keys = (
                sampler.draw_phase()
                if workload == "random"
                else sampler.draw("q32-s8-r0")
            )
            assert (
                len(set(keys))
                == len(keys)
                == (sampler.batch if workload == "random" else 32)
            )
            query = r.Row(
                row.b,
                row.txi,
                row.i,
                row.tx,
                "lookup",
                keys,
                (),
                tuple(mapping.get(k, 0) for k in keys),
            )
            query_hash.update(query.version() + r.U16.pack(len(keys)) + b"".join(keys))
            for name in r.round_robin(arms, calls):
                c, memo = clients[name]
                handler = (
                    overlap.execute if name in overlap.MODES else admission.execute
                )
                if name in cohort.MODES:
                    handler = cohort.execute
                data = handler(query, c, memo, state, history)
                peak = data.pop("peak_cache_B")
                data.pop("cache_B")
                assert peak <= r.LIMIT
                counter = counters[name]
                counter.update(data)
                counter.update(calls=1, keys=len(keys))
                counter["peak_B"] = max(peak, counter["peak_B"])
            calls += 1
            items += len(keys)
        t = r.NOW()
        for s in {k[0] for k, _ in row.writes}:
            old = state.shard_root(s)
            if any(c.roots[s] == old for c, _ in clients.values()):
                history[s, old] = state.page(s)
        maintenance_start = r.NOW()
        state.update(row.writes)
        index_ns = r.NOW() - maintenance_start
        if step % 512 == 0:
            live = {
                (p, root)
                for c, _ in clients.values()
                for p, root in enumerate(c.roots)
                if root is not None
            }
            history = {key: data for key, data in history.items() if key in live}
        update_ns = r.NOW() - t
        for counter in counters.values():
            counter.update(update_ns=update_ns, index_only_ns=index_ns, changes=1)
        for key, val in row.writes:
            if val:
                mapping[key] = val
            else:
                del mapping[key]
        if step % 20000 == 0:
            print(label, step, calls, flush=True)
    assert (step, calls, len(mapping)) == (138419, 17302, 326989)
    rows = []
    for period, stats in groups.items():
        for name, acc in stats.items():
            init = build + setup[name] if period == 1 else 0
            rows.append(
                dict(
                    arm=name,
                    period=period,
                    seed=seed,
                    digest=query_hash.hexdigest(),
                    workload=workload,
                    phases=sampler.phase
                    if workload == "random"
                    else (calls + 31) // 32,
                    items=items,
                    init_ns=init,
                    bytes=acc["request_B"] + acc["reply_B"],
                    total_ns=init
                    + acc["update_ns"]
                    + acc["client_ns"]
                    + acc["server_ns"],
                    **acc,
                )
            )
    bench.write_csv(OUT / f"replay-{label}.csv", rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("label")
    p.add_argument(
        "arms",
        nargs="+",
        choices=[*CONFIGS, *overlap.MODES, *cost.MODES, *cohort.MODES],
    )
    p.add_argument("--seed", type=int, default=SEED)
    p.add_argument("--workload", choices=["random", "drift"], default="random")
    args = p.parse_args()
    run(args.arms, args.label, args.seed, args.workload)
