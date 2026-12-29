"""Describe actual return gaps and cold-session boundaries without using algorithm results."""
import argparse
import csv
from collections import Counter
from pathlib import Path

def analyze(trace, anchor, days):
    # Look behind each caller, including across cache-clear boundaries.
    previous, counts, seen = {}, Counter(), Counter()
    policies = (0, 1, 3, 7)
    firsts = {p: Counter() for p in policies}
    with trace.open() as f:
        for line in f:
            if not line.startswith("Q\t"):
                continue
            _, pos, caller, _, packed = line.rstrip("\n").split("\t")
            block = int(pos[:8], 16)
            keys = tuple(v.partition("=")[0] for v in packed.split(","))
            assert 0 <= block-anchor < days*43200
            before = previous.get(caller)
            category = ("first" if before is None else
                        "multi-transition" if len(before[1]) != 1 or len(keys) != 1 else
                        "repeat" if before[1] == keys else "switch")
            previous[caller] = (block, keys)
            counts[category] += 1
            for p in policies:
                if before is None or (p and (block-anchor)//(43200*p) != (before[0]-anchor)//(43200*p)):
                    firsts[p][category] += 1
            if before is not None:
                gap = (block - before[0])*2
                assert gap >= 0
                age = next((k for secs,k in [(60,"<1 minute"),(3600,"1m to <1h"),(86400,"1h to <1d"),(259200,"1d to <3d"),(604800,"3d to <7d")] if gap < secs), ">=7d")
                seen[category,age] += 1
    assert sum(firsts[0].values()) == len(previous)
    return counts, firsts, seen

def write(path, header, rows):
    with path.open("w",newline="") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("trace", type=Path); p.add_argument("anchor",type=int); p.add_argument("days",type=int)
    args=p.parse_args()
    d=Path(__file__).parent
    counts,firsts,seen=analyze(args.trace,args.anchor,args.days)
    write(d/"analysis-cold-starts.csv", ("reset_days","category","queries","first_client_query_since_clear"),
          ((p,g,counts[g],qs[g]) for p,qs in firsts.items() for g in ["first","switch","repeat","multi-transition"]))
    write(d/"analysis-return-gaps.csv",("category","elapsed_since_previous_query_by_same_caller","queries"),
          ((g,a,n) for (g,a),n in sorted(seen.items())))
