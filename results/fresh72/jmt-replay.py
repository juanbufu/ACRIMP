"""Replay the frozen 1 MiB native JMT three times on the published next window."""
import csv
import hashlib
import json
import statistics
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
DATA = ROOT / "data/raw/farcaster-next72h"


def main():
    binary = Path(sys.argv[1]).resolve()
    manifest = json.loads((DATA / "inputs.json").read_text())
    tsv = DATA / "inputs.tsv"
    with tsv.open("rb") as source:
        assert hashlib.file_digest(source,"sha256").hexdigest() == manifest["input_sha256"]
    with (ROOT/"results/native-jmt/raw-runs.csv").open() as previous:
        old_roots = {r["final_root"] for r in csv.DictReader(previous) if r["workload"] == "farcaster"}
    runs = []
    for rep in range(3):
        output = subprocess.check_output([binary,tsv,"farcaster","caller","cache","1048576"],text=True)
        r, = csv.DictReader(output.splitlines())
        assert {r["initial_root"]} == old_roots  # adjacency with prior position
        assert r["answer_digest"] == manifest["read_answers_sha256"]
        for field in ("queries","key_reads","write_groups"):
            assert int(r[field]) == manifest[field]
        assert int(r["present"]) == manifest["present_reads"]
        assert int(r["peak_client_B"]) <= 1048576
        assert int(r["bytes"]) == int(r["request_B"]) + int(r["reply_B"])
        runs.append(dict(rep=rep, **r))
    for field in ("answer_digest","root_digest","initial_root","final_root","request_B","reply_B","exact_hits","hash_refs"):
        assert len({r[field] for r in runs}) == 1
    with (OUT/"jmt-runs.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=runs[0]);writer.writeheader();writer.writerows(runs)
    timing = ["init_ns","updates_ns","server_ns","client_ns","session_setup_ns","total_ns"]
    details = {k: statistics.median(int(r[k]) for r in runs) for k in timing}
    details["query_ns"] = statistics.median(int(r["server_ns"])+int(r["client_ns"])+int(r["session_setup_ns"]) for r in runs)
    report = dict(budget_B=1048576, runs=3, empirical_cpu_median=details,
                  peak_client_B=max(int(r["peak_client_B"]) for r in runs),
                  **{k:int(runs[0][k]) for k in ("queries","key_reads","present","write_groups","request_B","reply_B","bytes","exact_hits","hash_refs")},
                  read_answers_sha256=runs[0]["answer_digest"], position_roots_sha256=runs[0]["root_digest"],
                  old_final_equals_fresh_initial=True, input_file_sha256=manifest["input_sha256"])
    (OUT/"jmt-summary.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
