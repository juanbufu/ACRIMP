"""Time the two real implementations in alternating order. Each replay starts cold."""
import argparse
import csv
import io
import json
import subprocess
import sys
from pathlib import Path
from statistics import median

from screening.daily_binding import replay as r

OUT = r.ROOT / "results/native-jmt"
TRACES = ("farcaster", "caller", "payer")


def record(workload, rep, rust_first, binary):
    dataset = "farcaster" if workload == "farcaster" else "usdc"
    split = "payer" if workload == "payer" else "caller"
    ours_path = OUT / f"paired-{workload}-{rep}-proofcache.json"
    rust_path = OUT / f"paired-{workload}-{rep}-jmt.csv"
    for mode in (("jmt", "ours") if rust_first else ("ours", "jmt")):
        if mode == "jmt":
            cmd = [str(binary), str(OUT / f"inputs-{dataset}.tsv"), dataset, split, "cache", "1048576"]
            proc = subprocess.run(cmd, text=True, capture_output=True, check=True)
            rust_path.write_text(proc.stdout)
        else:
            subprocess.run([sys.executable, "-m", "screening.binding_workloads.native_jmt_proofcache",
                            workload, "1024", str(rep), str(ours_path)], cwd=r.ROOT, check=True)
    ours = json.loads(ours_path.read_text())
    jmt, = csv.DictReader(io.StringIO(rust_path.read_text()))
    inputs = json.loads((OUT / "inputs.json").read_text())
    expected = next(x for x in inputs if x["file"] == f"inputs-{dataset}.tsv")
    assert jmt["answer_digest"] == expected["read_answers_sha256"]
    assert int(jmt["queries"]) == ours["reads"] and int(jmt["write_groups"]) == ours["writes"]
    assert int(jmt["peak_client_B"]) <= 1048576 and ours["peak_B"] <= 1048576
    return dict(workload=workload, rep=rep, first="jmt" if rust_first else "proofcache",
                ours_B=ours["bytes"], jmt_B=int(jmt["bytes"]), ours_ns=ours["total_ns"],
                jmt_ns=int(jmt["total_ns"]), jmt_exact_hits=int(jmt["exact_hits"]),
                jmt_hash_refs=int(jmt["hash_refs"]), jmt_peak_B=int(jmt["peak_client_B"]))


def write_csv(path, rows):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    rows = []
    for rep in range(3):
        for workload in TRACES[rep:] + TRACES[:rep]:
            result = record(workload, rep, (rep + TRACES.index(workload)) % 2 == 0, args.binary.resolve())
            rows.append(result)
            print(workload, rep, result["jmt_B"], result["jmt_ns"], flush=True)
    write_csv(OUT / "paired-runs.csv", rows)
    summaries = []
    for workload in TRACES:
        group = [x for x in rows if x["workload"] == workload]
        assert len({(x["ours_B"], x["jmt_B"], x["jmt_exact_hits"], x["jmt_hash_refs"]) for x in group}) == 1
        g = group[0]
        deltas = [(x["ours_ns"] - x["jmt_ns"]) / 1e6 for x in group]
        summaries.append(dict(workload=workload, proofcache_B=g["ours_B"], jmt_cache_B=g["jmt_B"],
            saved_B=g["jmt_B"]-g["ours_B"], saved_pct=100*(1-g["ours_B"]/g["jmt_B"]),
            ours_cpu_s=median(x["ours_ns"] for x in group)/1e9,
            jmt_cpu_s=median(x["jmt_ns"] for x in group)/1e9,
            paired_cpu_delta_ms=median(deltas), min_delta_ms=min(deltas), max_delta_ms=max(deltas)))
    write_csv(OUT / "paired-summary.csv", summaries)
