"""Independently join the fault and resource runs to the archived clean replay."""
import csv
import gzip
import json
import struct
from collections import Counter
from hashlib import sha256
from pathlib import Path

RESULTS = Path(__file__).resolve().parents[1]
FAULTS = RESULTS / "session-recovery" / "outputs"
BASE = RESULTS / "cache-lifetime" / "outputs"
MEM = RESULTS / "session-resources"


def read_csv(path):
    op = gzip.open if path.suffix == ".gz" else open
    with op(path, "rt", newline="") as f:
        return list(csv.DictReader(f))


def read_json(path):
    return json.loads(path.read_text())


def main():
    totals = {}
    for arm in ("proofcache", "cmp-router"):
        old = read_csv(BASE / f"{arm}-1d-queries.csv.gz")
        reference = read_json(BASE / f"{arm}-1d-r0.json")
        warm = [int(r["seq"]) for r in old if r["cold"] == "0"]
        assert (len(old), len(warm)) == (66513, 66353)
        for case in ["none-0"] + [f"{fault}-{step}" for fault in ("client", "server", "drop") for step in (100, 1000)]:
            tag = f"{arm}-{case}"
            step = int(case.split("-")[1])
            schedule = set(warm[step-1::step]) if step else set()
            rows = read_csv(FAULTS / f"{tag}.csv.gz")
            h, c = sha256(), Counter()
            for orig, row in zip(old, rows, strict=True):
                seq = int(row["seq"])
                assert seq == int(orig["seq"]) and bool(int(row["injected"])) == (seq in schedule)
                sizes = [int(row[k]) for k in ("first_req", "first_reply", "retry_req", "retry_reply")]
                h.update(struct.pack(">4I", *sizes))
                if not step:
                    assert sizes[:2] == [int(orig["request_B"]), int(orig["reply_B"])]
                outcome = row["outcome"]
                assert outcome in {"ok", "timeout", "server_reject", "client_reject"}
                assert (sizes[2] > 0) == (sizes[3] > 0) == (outcome != "ok")
                if outcome == "server_reject":
                    assert sizes[1] == 1
                if case.startswith("drop-"):
                    assert (outcome == "timeout") == (seq in schedule)
                c[outcome] += 1
                c["bytes"] += sum(sizes)
            for rep in range(3):
                run = read_json(FAULTS / f"{tag}-r{rep}.json")
                assert run["wire_sha256"] == h.hexdigest() and run["total_B"] == c["bytes"]
                assert run["roots_answers_sha256"] == reference["roots_answers_sha256"]
                assert run["wrong_accept"] == 0 and run["queries"] == len(old)
                assert run["recoveries"] == run["extra_rounds"] == len(old)-c["ok"]
                assert run["injected"] == len(schedule) and run["peak_client_B"] <= 2**20
            totals[arm, case] = c["bytes"], len(old)-c["ok"], len(schedule)
        for i in range(3):
            assert read_json(MEM / f"{arm}-{i}.json")["wire_sha256"] == reference["wire_sha256"]
        m = read_json(MEM / f"{arm}-retained.json")
        days = read_csv(MEM / f"{arm}-days.csv")
        sessions = read_csv(MEM / f"{arm}-sessions.csv")
        assert len(days) == 30 and len(sessions) == 160
        assert max(int(x["peak_B"]) for x in sessions) == m["max_session_peak_B"]
        for field in ["mirrors", "shared", "combined", "active"]:
            assert max(int(x[field]) for x in days) == m[field+"_peak"]
        assert m["combined_peak"] == sum(m["combined_peak_details"][k] for k in ("combined_mirror_B", "combined_shared_B"))
    # Check the actual manuscript-independent figures shown in the reader's table.
    readme = Path(__file__).with_name("README.md").read_text()
    for (arm, case), (a, rt, n) in totals.items():
        if arm == "proofcache":
            b, other_rt, _ = totals["cmp-router", case]
            assert rt == other_rt
            row = f"| {n:,} | {a:,} | {b:,} | {b-a:,} | {(b-a)/b:.3%} | {rt:,} |"
            assert row in readme, row
    print("PASS: 14 monthly fault ledgers, 42 runs, 6 clean CPU runs and 320 caller-day memory records.")


if __name__ == "__main__":
    main()
