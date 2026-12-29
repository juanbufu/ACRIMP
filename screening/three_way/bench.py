"""Cold, matched replays of the frozen three-action ENS expiry experiment."""
import csv
import gzip
import hashlib
import json
import platform
import sys
import time

from screening.binding_workloads.ens_controlled_bench import event_stream, wire, write_rows
from screening.binding_workloads.ens_bench_kernel import ens_codec, table_commitment
from screening.daily_binding.replay import LIMIT, ROOT
from . import holdout, kernel

OUT = ROOT / "results/three-way-holdout"
ARMS = ("auto", "A", "B", "C", "A+C", "B+C", "PICKLE", "Miller", "compact-cold")
SEEDS = (101, 202, 303, 404, 505)
RATES = (0, 25, 50, 75, 100)
FROZEN = "ec42aeacd520da7037de59644a176e328fbef1800029737af16ff09b71bbcd55"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest():
    if digest(OUT / "protocol.md") != FROZEN:
        raise ValueError("frozen protocol changed")
    source = sorted(p for p in (ROOT / "screening").rglob("*.py")
                    if p.parent.name in {"three_way", "daily_binding", "binding_workloads"}
                    and p.name != "figures.py")
    code = hashlib.sha256()
    for path in source:
        code.update(str(path.relative_to(ROOT)).encode() + bytes.fromhex(digest(path)))
    record = dict(protocol=FROZEN, python=sys.version, platform=platform.platform(),
                  schedule=digest(OUT / "schedules.json.gz"), source=digest(OUT / "trace-manifest.json"),
                  code=code.hexdigest(), seeds=SEEDS, rates=RATES, arms=ARMS, reps=3,
                  budget_bytes=LIMIT)
    path = OUT / "run-manifest.json"
    result = json.dumps(record, indent=2) + "\n"
    if (OUT / "runs.csv").exists() and (not path.exists() or path.read_text() != result):
        raise ValueError("input/code changed; restart as a new matched series")
    path.write_text(result)


def main():
    manifest()
    keys, values, writes = holdout.load_bundle()
    mapping = {wire(k): int.from_bytes(v, "big") for k, v in zip(keys, values) if any(v)}
    final = mapping.copy()
    for i, value in writes:
        final[wire(keys[i])] = int.from_bytes(value, "big")
    with ens_codec("snapshot"):
        bounds = (table_commitment(mapping).hex(), table_commitment({k:v for k,v in final.items() if v}).hex())
    schedules = {(r["seed"], r["rate_percent"]): r["rows"]
                 for r in json.loads(gzip.decompress((OUT / "schedules.json.gz").read_bytes()))}
    source = json.loads((OUT / "trace-manifest.json").read_text())
    hashes = {(r["seed"], r["rate_percent"]): r["query_sequence_sha256"] for r in source["scenarios"]}
    path = OUT / "runs.csv"
    rows = []
    if path.exists():
        with path.open() as stream:
            rows = list(csv.DictReader(stream))
    seen = {(int(r["rep"]), int(r["seed"]), int(r["rate_percent"]), r["arm"]) for r in rows}
    started = time.monotonic()
    for rep in range(3):
        for j, seed in enumerate(SEEDS):
            for h in range(len(RATES)):
                rate = RATES[(rep+j+h) % len(RATES)]
                timeline = schedules[seed, rate]
                expected = hashlib.sha256(json.dumps(timeline, separators=(",", ":")).encode()).hexdigest()
                assert hashes[seed,rate] == expected
                events = event_stream(keys, values, writes, timeline)
                shift = (rep+j+h) % len(ARMS)
                for arm in ARMS[shift:] + ARMS[:shift]:
                    label = (rep, seed, rate, arm)
                    if label in seen:
                        continue
                    out = kernel.run(arm, mapping, events)
                    assert out["queries"] == out["verified_queries"] == len(timeline) == 512
                    assert out["peak_B"] <= LIMIT and out["max_used_page_B"] <= 4096
                    assert out["sessions"] == 8 and out["updates"] == len(writes)
                    assert out["bytes"] == out["request_B"] + out["reply_B"]
                    assert (out["initial_root"], out["final_root"]) == bounds
                    assert out["total_ns"] >= out["query_ns"] > 0
                    rows.append(dict(rep=rep, seed=seed, rate_percent=rate, schedule_sha256=expected, **out))
                    seen.add(label)
                    write_rows(path, rows)
                    if len(rows) % 9 == 0:
                        print(f"{len(rows)}/675 replays, {time.monotonic()-started:.1f} s", flush=True)
    assert len(rows) == len(seen) == 675
    for seed in SEEDS:
        for rate in RATES:
            for arm in ARMS:
                group = [r for r in rows if (int(r["seed"]), int(r["rate_percent"]), r["arm"]) == (seed, rate, arm)]
                fields = ("bytes","request_B","reply_B","a_n","b_n","c_n","peak_B","schedule_sha256")
                assert len(group) == 3 and len({tuple(str(r[k]) for k in fields) for r in group}) == 1
    print("verified independent boundary roots, identical paired bytes, replies, choices and budgets")


if __name__ == "__main__":
    main()
