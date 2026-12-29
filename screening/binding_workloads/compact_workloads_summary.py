"""Count savings at natural query boundaries; separate history from cold codec overhead."""
import csv
import gzip
from collections import Counter
from itertools import groupby
from statistics import median

from . import bench
from .compact_workloads import OUT

COMPARISONS = (
    ("batch sharing", "paths", "batch"),
    ("cold cache protocol", "batch", "batch-cache-cold"),
    ("cross-query history", "batch-cache-cold", "batch-cache"),
    ("frozen local algorithm", "batch-cache", "compact-deep"),
)


def analyze(name):
    with (OUT / f"{name}-runs.csv").open() as f:
        runs = list(csv.DictReader(f))
    totals = {v["arm"]:int(v["bytes"]) for v in runs if v["rep"] == "0"}
    cpu = {(v["arm"],int(v["rep"])):int(v["total_ns"]) for v in runs}
    effects = {tag:Counter() for tag,_,_ in COMPARISONS}
    with gzip.open(OUT / f"{name}-queries.csv.gz","rt") as f:
        for _, items in groupby(csv.DictReader(f),key=lambda v:v["seq0"]):
            group = {v["arm"]:v for v in items}
            assert set(group) == set(totals)
            for tag,src,dst in COMPARISONS:
                a,b = group[src],group[dst]
                for field in ("position","session","keys"):
                    assert a[field] == b[field]
                req = int(a["request_B"])-int(b["request_B"])
                rsp = int(a["reply_B"])-int(b["reply_B"])
                if tag == "batch sharing":
                    assert req == 0
                    if a["keys"] == "1":
                        assert rsp == 0
                effect = effects[tag]
                delta = req+rsp
                effect["wins" if delta > 0 else "losses" if delta < 0 else "ties"] += 1
                effect["request_saved_B"] += req
                effect["reply_saved_B"] += rsp
    rows = []
    for tag,src,dst in COMPARISONS:
        c = effects[tag]
        net = c["request_saved_B"] + c["reply_saved_B"]
        assert net == totals[src]-totals[dst]
        assert c["wins"]+c["losses"]+c["ties"] == int(runs[0]["queries"])
        cpu_pair = median(cpu[(dst,i)]-cpu[(src,i)] for i in range(3))/1e9
        rows.append(dict(workload=name, effect=tag, baseline=src, method=dst,
            baseline_B=totals[src],method_B=totals[dst],net_saved_B=net,
            saved_pct=round(100*net/totals[src],6),
            request_saved_B=c["request_saved_B"], reply_saved_B=c["reply_saved_B"],
            wins=c["wins"], losses=c["losses"], ties=c["ties"],
            paired_extra_cpu_s="" if "batch-cache-cold" in (src,dst) else round(cpu_pair,6)))
    bench.write_csv(OUT / f"{name}-effects.csv",rows)


if __name__ == "__main__":
    for workload in ("earlier-farcaster","usdc-caller","usdc-payer"):
        analyze(workload)
