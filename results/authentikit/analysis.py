"""Aggregate the committed design's three paired runs; do not execute either method.

Default paths match results/kim-ancestor: outputs/pair-{1,2,3}/ARM.json
and ARM-1d-queries.csv.gz. Each run's total_ns includes shared-index build,
session setup, edits, resets, exchange and native-helper CPU. Each query
row's query_cpu_ns likewise includes both Python and any native helper.
Subset CPU cannot be charged a share of index maintenance without a model.
"""
import argparse
import csv
import gzip
import json
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
MONTH = HERE.parent / "cache-lifetime"
REF = MONTH / "outputs/proofcache-1d-queries.csv.gz"
SERVICE = "00000000fc700472606ed4fa22623acf62c60553"
ID = ("seq", "block", "caller", "type", "day", "cold")
SCOPES = {"all": 66513, "switch": 35654, "repeat": 30609, "first": 11,
          "multi": 239, "service": 33784, "service-switch": 3590}


def csv_rows(path, stack):
    return csv.DictReader(stack.enter_context(gzip.open(path, "rt")))


def aggregate(folder, arms):
    stats = [{s: Counter() for s in SCOPES} for _ in arms]
    digests = [sha256() for _ in arms]
    runs = [json.loads((folder / (a + ".json")).read_text()) for a in arms]
    with ExitStack() as stack:
        ledgers = [csv_rows(folder / (a + "-1d-queries.csv.gz"), stack) for a in arms]
        for ref, *rows in zip(csv_rows(REF, stack), *ledgers, strict=True):
            scopes = ["all", ref["type"]]
            if ref["caller"] == SERVICE:
                scopes.append("service")
                if ref["type"] == "switch":
                    scopes.append("service-switch")
            for i, row in enumerate(rows):
                assert all(row[k] == ref[k] for k in ID), (folder, arms[i], ref["seq"])
                req, resp = int(row["request_B"]), int(row["reply_B"])
                cpu = int(row["query_cpu_ns"])
                assert min(req, resp, cpu) >= 0
                if "child_cpu_ns" in row:
                    parent_ns, child_ns = int(row["parent_cpu_ns"]), int(row["child_cpu_ns"])
                    assert min(parent_ns, child_ns) >= 0 and cpu == parent_ns + child_ns
                    assert 0 <= int(row["cache_B"]) <= 2**20
                if i == 0:  # Every ACRIMP packet's byte lengths must match original replay.
                    assert (req, resp) == (int(ref["request_B"]), int(ref["reply_B"]))
                digests[i].update(req.to_bytes(4, "big") + resp.to_bytes(4, "big"))
                for s in scopes:
                    stats[i][s].update(n=1, req=req, resp=resp, cpu=cpu, cold=int(row["cold"]))

    reference = json.loads((MONTH/"outputs/proofcache-1d-r0.json").read_text())
    oracle = json.loads((HERE/"root-oracle.json").read_text())
    for arm, r, counts, digest in zip(arms, runs, stats, digests, strict=True):
        if arm == arms[0]:
            assert r["roots_answers_sha256"] == reference["roots_answers_sha256"]
            assert r["root"] == reference["root"]
        elif arm.startswith("authentikit"):
            assert r["roots_answers_sha256"] == oracle["native_roots_answers_sha256"]
            assert r["root"] == oracle["final_native_root"]
        assert r["ttl"] == 1 and r["purges"] == 29 and r["writes"] == 15290
        assert r["peak_B"] <= 2**20 and counts["all"]["cold"] == 160
        assert digest.hexdigest() == r["wire_sha256"]
        for s, n in SCOPES.items():
            c = counts[s]
            assert c["n"] == n
            if s in r["stats"]:
                raw = r["stats"][s]
                assert (raw["queries"],raw["request_B"],raw["reply_B"],raw["query_ns"]) == (
                    c["n"],c["req"],c["resp"],c["cpu"])
        assert r["total_ns"] >= counts["all"]["cpu"]
        if "phase_ns" in r:
            assert r["read_answers_sha256"] == oracle["read_answers_sha256"]
            assert sum(v["parent"] for v in r["phase_ns"].values()) == r["parent_measured_ns"]
            assert r["total_ns"] == r["parent_measured_ns"] + r["child_reaped_ns"]
            if arm.startswith("authentikit"):
                assert r["child_reaped_ns"] > 0 and r["stats"]["switch"]["child_ns"] > 0
                assert abs(r["child_measured_ns"]-r["child_reaped_ns"]) <= 0.1*r["child_reaped_ns"], (
                    arm, r["child_measured_ns"], r["child_reaped_ns"], "check live/reaped CPU units")
            else:
                assert r["child_reaped_ns"] == 0
    return stats, runs, [d.hexdigest() for d in digests]


def write(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def summarize(root, out, arms):
    paired = []
    wire_ids = set()
    for rep in range(1, 4):
        stats, runs, digests = aggregate(root / f"pair-{rep}", arms)
        assert all(r["arm"] == a and r["rep"] == rep for r, a in zip(runs, arms, strict=True))
        wire_ids.add(tuple(digests))
        for j, comparator in enumerate(arms[1:], 1):
            for s, n in SCOPES.items():
                ac, ak = stats[0][s], stats[j][s]
                a, b = ac["req"] + ac["resp"], ak["req"] + ak["resp"]
                ca, cb = ((runs[0]["total_ns"], runs[j]["total_ns"]) if s == "all"
                          else (ac["cpu"], ak["cpu"]))
                paired.append(dict(pair=rep, comparator=comparator, scope=s, queries=n,
                    acrimp_request_B=ac["req"], acrimp_reply_B=ac["resp"], acrimp_total_B=a,
                    auth_request_B=ak["req"], auth_reply_B=ak["resp"], auth_total_B=b,
                    saved_B=b-a, saved_pct=round(100*(b-a)/b, 6),
                    cpu_scope="whole_replay" if s == "all" else "exchange_only",
                    acrimp_cpu_s=ca/1e9, auth_cpu_s=cb/1e9, paired_delta_cpu_s=(ca-cb)/1e9))
    assert len(wire_ids) == 1, "packet sizes varied across runs"
    summary = []
    for comparator, s in ((arm, s) for arm in arms[1:] for s in SCOPES):
        group = [r for r in paired if r["scope"] == s and r["comparator"] == comparator]
        row = {k:v for k,v in group[0].items() if k!="pair" and not k.endswith("_cpu_s")}
        for k in ("acrimp_cpu_s", "auth_cpu_s", "paired_delta_cpu_s"):
            row["median_"+k] = median(r[k] for r in group)
        delta = [r["paired_delta_cpu_s"] for r in group]
        row.update(min_paired_delta_cpu_s=min(delta), max_paired_delta_cpu_s=max(delta))
        summary.append(row)
    out.mkdir(exist_ok=True, parents=True)
    write(out/"paired-runs.csv", paired)
    write(out/"summary.csv", summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--outputs", type=Path, default=HERE/"outputs")
    p.add_argument("--dest", type=Path, default=HERE)
    p.add_argument("--arms", nargs="+", default=("proofcache","authentikit-buffer","authentikit-retrieve"),
                   metavar="ARM", help="ACRIMP first, then each Authentikit configuration")
    args = p.parse_args()
    if len(args.arms) < 2 or len(args.arms) != len(set(args.arms)):
        p.error("supply two or more distinct arms")
    summarize(args.outputs,args.dest,args.arms)
