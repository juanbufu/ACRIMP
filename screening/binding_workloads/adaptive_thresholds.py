"""Enumerate distinct threshold decisions on the exact address trace, before timing."""

import argparse
from collections import Counter

from screening.daily_binding import replay as r

from . import adaptive_holdout as h
from . import bench, full90, policies


def main(seed):
    c = policies.WorkloadClient("points", 65535)
    sampler = h.PhaseSampler(full90.initial(), seed)
    histogram = Counter()
    for _ in range(17302):
        keys = sampler.draw_phase()
        for local in r.group(keys).values():
            histogram[sum(not c.has_key(k) for k in local)] += 1
        for k in keys:
            # Relevant only to exact address retention, which every policy updates
            # identically after each verified query, including nonmembers.
            c.remember(k, 0, bytes(32), bytes(32))
    out = [
        {"seed": seed, "missing": n, "groups": count}
        for n, count in sorted(histogram.items())
    ]
    bench.write_csv(h.OUT / f"threshold-support-{seed}.csv", out)
    print(sorted(histogram), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("seed", type=int)
    main(p.parse_args().seed)
