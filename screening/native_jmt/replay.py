"""Run the release binary and check native proof answers against the input export."""
import argparse
import csv
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "results/native-jmt"
CASES = [("farcaster", "caller"), ("usdc", "caller"), ("usdc", "payer")]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    expected = {r["file"]: r for r in json.loads((OUT / "inputs.json").read_text())}
    rows = []
    for budget in (1048576, 65536, 131072, 262144, 524288, 4194304, 33554432):
        for rep in range(3 if budget == 1048576 else 1):
            for case_index, (workload, deployment) in enumerate(CASES):
                arms = ["raw", "cache"] if budget == 1048576 else ["cache"]
                if (rep + case_index) % 2:
                    arms.reverse()
                for arm in arms:
                    path = OUT / f"inputs-{workload}.tsv"
                    output = subprocess.check_output(
                        [args.binary, path, workload, deployment, arm, str(budget)], text=True
                    )
                    row, = csv.DictReader(output.splitlines())
                    truth = expected[path.name]
                    assert row["answer_digest"] == truth["read_answers_sha256"]
                    for column in ["queries", "key_reads", "write_groups"]:
                        assert int(row[column]) == truth[column]
                    assert int(row["present"]) == truth["present_reads"]
                    assert int(row["peak_client_B"]) <= budget
                    rows.append(dict(rep=rep, **row))
                    print(workload, deployment, arm, budget, rep, row["bytes"], flush=True)
    for workload in {r["workload"] for r in rows}:
        same = [r for r in rows if r["workload"] == workload]
        for col in ("root_digest", "initial_root", "final_root", "answer_digest"):
            assert len({r[col] for r in same}) == 1
    for r in rows:
        same = [q for q in rows if all(q[k] == r[k] for k in ("workload","deployment","arm","budget_B"))]
        for col in ("bytes", "request_B", "reply_B", "exact_hits", "hash_refs"):
            assert len({q[col] for q in same}) == 1
    with (OUT / "raw-runs.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
