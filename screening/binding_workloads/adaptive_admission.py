"""Cold-start page admission on the same omission wire and authenticated index."""
import argparse
import math
from array import array
from bisect import bisect_left
import sys
from collections import Counter
from hashlib import sha256
from unittest.mock import patch

from screening.daily_binding import replay
from . import bench, omit, policies, schedules

OUT = replay.ROOT / "results/adaptive-admission"
CASES = ("native", "mixed16", "q32-s8-r75", "changing", "drift")
CONFIGS = {f"q{v}": ("q_threshold", v) for v in (1, 2, 4, 8, 16, 32, policies.NEVER)}
CONFIGS.update({f"freq{v}": ("freq_threshold", v) for v in (2, 8, 32)})
CONFIGS.update({f"rent{v}": ("rent", v) for v in (25, 50, 100)})
CONFIGS.update({f"recent{v}": ("recent", v) for v in (8, 32)})
CONFIGS["distance-cost"] = ("distance-cost", 0)
CONFIGS["epoch-rent"] = ("epoch-rent", 0)
CONFIGS["epoch-only"] = ("epoch-only", 0)
CONFIGS["posterior-rent"] = ("posterior-rent", 0)
CONFIGS["epoch-no-forecast"] = ("epoch-no-forecast", 0)
CONFIGS["group-rent"] = ("group-rent", 0)
CONFIGS["group-twice"] = ("group-twice", 0)
CONFIGS["group-missing"] = ("group-missing", 0)
CONFIGS["group-any"] = ("group-any", 0)
CONFIGS["group-economic"] = ("group-economic", 0)
for horizon in (0, 1, 2, 4, 8, 16, 32, 64, 128, 65535):
    CONFIGS[f"group-h{horizon}"] = ("group-horizon", horizon)
for threshold in (37, 62, 75, 87, 125, 150, 200):
    CONFIGS[f"rent{threshold}"] = ("rent", threshold)
for density in (2, 4, 8, 16):
    for age in (4, 8, 16, 32):
        CONFIGS[f"d{density}a{age}"] = ("density-age", density * 100 + age)
    CONFIGS[f"d{density}twice"] = ("two-hit", density)


class Adaptive(policies.WorkloadClient):
    def __init__(self, name, param):
        super().__init__(name, param)
        self.page_estimate = 16384
        self.page_space = replay.LIMIT - self.size
        self.clock = 0
        if name != "distance-cost":
            self.hits = array("I", [0]) * 256
            self.size += sys.getsizeof(self.hits)
            if name == "posterior-rent":
                self.long_gaps = array("I", [0]) * 256
                self.size += sys.getsizeof(self.long_gaps)
            self.peak = self.size
            self.page_space = replay.LIMIT - self.size

    def store(self, prefix, page, root, hint=None):
        super().store(prefix, page, root, hint)
        self.page_estimate += (len(page) - self.page_estimate) / 8

    def mode(self, prefix, keys):
        self.touch[prefix] = self.t
        # seen records each shard's last serial number; last holds the sorted serials.
        previous = self.seen[prefix]
        pos = bisect_left(self.last, previous)
        distance = 256 - pos
        self.clock += 1
        self.last.pop(pos)
        self.last.append(self.clock)
        self.seen[prefix] = self.clock
        if self.pages[prefix] is not None:
            return b"C"
        missing = sum(not self.has_key(k) for k in keys)
        rent = missing * (19 + self.avg_point[prefix])
        slots = max(1, self.page_space / (self.page_estimate + 128))
        if self.kind != "distance-cost":
            if previous and distance <= slots:
                self.hits[prefix] += 1
            else:
                if self.kind == "posterior-rent":
                    self.long_gaps[prefix] += int(bool(previous))
                else:
                    self.hits[prefix] = 0
                self.reuse[prefix] = 0
            # With h successful short returns and a uniform Beta prior, a
            # plug-in geometric forecast is h+1 further visits at the current rate.
            if self.kind == "epoch-only":
                return b"F" if self.hits[prefix] else b"P"
            self.reuse[prefix] += rent
            opportunities = self.hits[prefix] + 1
            if self.kind == "posterior-rent":
                # Count returns outside the possible cache lifetime as failures.
                # No extrapolation until this prefix has actually returned once.
                opportunities = (opportunities / (1 + self.long_gaps[prefix])) if previous else 0
            if self.kind == "epoch-no-forecast":
                opportunities = 0
            forecast = self.reuse[prefix] + rent * opportunities
            return b"F" if rent and forecast >= self.page_estimate else b"P"
        horizon = slots / distance if previous else 0
        # Bound long-gap influence. The current point reply need not be bought twice.
        carried = self.reuse[prefix] * max(0, 1 - distance / slots)
        self.reuse[prefix] = carried + rent
        buy = rent > 0 and carried + rent * (1 + horizon) >= self.page_estimate
        return b"F" if buy else b"P"


class GroupRent(policies.WorkloadClient):
    """Admit recurring prefix sets only when there is point rent left to avoid."""
    def __init__(self, name, param):
        super().__init__(name, param)
        self.signatures = bytearray(64 * 32)
        self.occupied = bytearray(64)
        self.size += sys.getsizeof(self.signatures) + sys.getsizeof(self.occupied)
        self.peak = self.size

    def inspect(self, keys):
        mask = 0
        for key in keys:
            mask |= 1 << key[0]
        signature = mask.to_bytes(32, "big")
        # Only need bounded past signatures. Collision evicts; exact comparison
        # prevents false matches. A singleton supplies no multi-shard evidence.
        slot = replay.U32.unpack_from(sha256(signature).digest())[0] % 64
        start = 32 * slot
        self.repeated = self.occupied[slot] and self.signatures[start:start + 32] == signature
        self.repeated = self.repeated and (self.kind == "group-any" or mask.bit_count() >= 2)
        self.pool_size = mask.bit_count()
        self.signatures[start:start + 32] = signature
        self.occupied[slot] = 1

    def mode(self, prefix, keys):
        previous = self.touch[prefix]
        self.touch[prefix] = self.t
        if self.pages[prefix] is not None:
            return b"C"
        if self.kind in ("group-twice", "group-any"):
            return b"F" if self.repeated else b"P"
        missing = sum(not self.has_key(k) for k in keys)
        if self.kind == "group-missing":
            return b"F" if self.repeated and missing else b"P"
        if self.kind in ("group-economic", "group-horizon"):
            # Discount isolated visits. Reappearance of the entire prefix set
            # promotes just the partitions that still have nontrivial point rent.
            rent = missing * (19 + self.avg_point[prefix])
            self.reuse[prefix] *= 0.5 ** ((self.t - previous) / 32)
            self.reuse[prefix] += rent
            if self.repeated and missing:
                # The probability of randomly redrawing a given m-prefix set
                # is 1 / binomial(256,m). More informative coincidences let us
                # risk more rent. This is a heuristic horizon in visits.
                horizon = (math.log2(math.comb(256, self.pool_size))
                           if self.kind == "group-economic" else self.param)
            else:
                horizon = 0
            return b"F" if rent and self.reuse[prefix] + rent * horizon >= 16384 else b"P"
        # In the cold case retain the whole page price as the admission
        # threshold. Each observed repetition of a multi-shard cohort doubles
        # the number of future comparable batches the planner is willing to cover.
        decay = 0.5 ** ((self.t - previous) / 32)
        rent = missing * (19 + self.avg_point[prefix])
        self.reuse[prefix] = decay * self.reuse[prefix] + rent
        if self.repeated:
            self.seen[prefix] = min(16, self.seen[prefix] + 1)
        else:
            self.seen[prefix] = 0
        extra = rent * ((1 << self.seen[prefix]) - 1)
        return b"F" if rent and self.reuse[prefix] + extra >= 16384 else b"P"


def execute(row, client, memo, state, history):
    if not isinstance(client, GroupRent):
        return omit.execute(row, client, memo, state, history)
    start = replay.NOW()
    client.inspect(row.q)
    planner = replay.NOW() - start
    result = omit.execute(row, client, memo, state, history)
    result["client_ns"] += planner
    return result


class Recent(policies.WorkloadClient):
    def mode(self, prefix, keys):
        past = self.touch[prefix]
        self.touch[prefix] = self.t
        if self.pages[prefix] is not None:
            return b"C"
        if self.kind == "density-age":
            density, age = divmod(self.param, 100)
            return b"F" if len(keys) >= density and past and self.t - past <= age else b"P"
        if self.kind == "two-hit":
            if len(keys) >= self.param:
                self.seen[prefix] += 1
                if self.seen[prefix] >= 2:
                    return b"F"
            return b"P"
        return b"F" if past and self.t - past <= self.param else b"P"


def factory(name, param):
    if name in ("distance-cost", "epoch-only", "epoch-rent", "posterior-rent", "epoch-no-forecast"):
        return Adaptive(name, param)
    if name in ("group-rent", "group-twice", "group-missing", "group-any", "group-economic", "group-horizon"):
        return GroupRent(name, param)
    if name in ("recent", "density-age", "two-hit"):
        return Recent(name, param)
    return policies.WorkloadClient(name, param)


class Changing(schedules.AddressSampler):
    def prefix_counts(self, size, spread, rotated, index):
        # Deliberately keep batch size constant while locality and concentration shift.
        phase = (index // 32) % 4
        width = (8, 8, 2, 2)[phase]
        if phase in (1, 3):
            selected = self.rng.sample(range(256), width)
        elif phase == 0:
            selected = self.hot[:8]
        else:
            offset = 8 + (index % 4) * 2
            selected = self.hot[offset:offset + 2]
        return Counter({s: 32 // width for s in selected})


class Drift(Changing):
    """Four same-size regimes, with fresh hot prefixes each time the cycle restarts."""
    def draw(self, origin):
        index = self.n_by_origin[origin]
        if index % 128 == 0:
            self.hot = self.rng.sample(range(256), 16)
            self.old_list = None
        keys = super().draw(origin)
        if index % 128 < 32:
            # Repeated point answers alone suffice in this phase.
            if self.old_list is None:
                self.old_list = keys
            return self.old_list
        return keys


def run(case, seed, only, rep, phases=False):
    base, source = replay.inputs()
    if case == "native":
        rows = source
    elif case in ("changing", "drift"):
        with patch.object(schedules, "AddressSampler", Drift if case == "drift" else Changing):
            rows = schedules.make_matched_schedule(base, source, "q32-s8-r0", seed)
    else:
        rows = schedules.make_matched_schedule(base, source, case, seed)
    assert [(r.version(), r.writes) for r in rows] == [(r.version(), r.writes) for r in source]
    digest = sha256()
    for row in rows:
        digest.update(row.version() + replay.U16.pack(len(row.q)) + b"".join(row.q))
    configs = {arm: CONFIGS[arm] for arm in only} if only else CONFIGS
    with patch.object(policies, "make_client", factory), patch.object(replay, "execute", execute):
        labels = None
        if phases and case in ("changing", "drift"):
            labels = [("hot8", "draw8", "rotate2", "draw2")[(i // 32) % 4]
                      for i in range(len(rows))]
        scores, by_phase, _ = bench.one(base, rows, configs, rep=rep, phase_labels=labels)
    if by_phase:
        bench.write_csv(OUT / f"{case}-{seed}-r{rep}-phases.csv", by_phase)
    for r in scores:
        assert r["versions"] == 290 and r["calls"] == 2012 and r["peak_cache_B"] <= replay.LIMIT
        r.update(source="72h", workload=case, seed=seed, query_sha256=digest.hexdigest())
    bench.write_csv(OUT / f"{case}-{seed}-r{rep}{'-subset' if only else ''}.csv", scores)
    best = min(scores, key=lambda r: r["bytes"])
    print(case, seed, best["strategy"], best["bytes"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("case", choices=CASES)
    p.add_argument("seed", type=int)
    p.add_argument("--only", nargs="+", choices=CONFIGS)
    p.add_argument("--rep", type=int, default=0)
    p.add_argument("--phases", action="store_true")
    args = p.parse_args()
    run(args.case, args.seed, args.only, args.rep, args.phases)
