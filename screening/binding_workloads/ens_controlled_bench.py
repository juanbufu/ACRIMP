"""Run the frozen ENS workload and persist matched, single-process observations."""
import csv
import gzip
import hashlib
import json
import platform
import sys
import time
from pathlib import Path

from screening.daily_binding.replay import LIMIT, ROOT, Row
from . import ens_bench_kernel as kernel
from . import ens_controlled_trace as trace

OUT = ROOT / "results/ens-controlled"
ARMS = ("proofcache", "compact-router", "leaf-router", "pickle-demand", "snapshot")
RATES = (0, 25, 50, 75, 100)
SEEDS = (101, 202, 303, 404, 505)
BUNDLE = ROOT / "results/ens-pilot/replay.json.gz"


def wire(key):
    if len(key) != 52:
        raise ValueError("invalid ENS record key")
    return key[20:] + key[:20]


def event_stream(keys, initial, updates, timeline):
    wire_keys = [wire(k) for k in keys]
    state = list(initial)
    events = []
    cursor = 0
    for slot, (at, owner, index) in enumerate(timeline):
        while cursor < at:
            ref, value = updates[cursor]
            state[ref] = value
            events.append((None, None, ((wire_keys[ref], int.from_bytes(value, "big")),)))
            cursor += 1
        # The checkpoint label encodes the public simulation position, identically for all arms.
        row = Row(at, slot, 0, "", "query", (wire_keys[index],), (), (int.from_bytes(state[index], "big"),))
        events.append((row, owner, ()))
    if cursor != len(updates):
        raise ValueError("workload did not consume the complete real write stream")
    return events


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_rows(path, rows):
    tmp = path.with_suffix(".part")
    with tmp.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def run_manifest():
    from subprocess import check_output
    dependencies = sorted(p for p in (ROOT/"screening").rglob("*.py")
                          if p.parent.name in ("daily_binding","binding_workloads") and
                          p.name not in ("ens_controlled_figures.py","ens_ch_pages.py"))
    record = dict(source_sha256=digest(BUNDLE), schedules_sha256=digest(OUT/"schedules.json.gz"), protocol_sha256=digest(OUT/"protocol.md"),
                  code_sha256=hashlib.sha256(b"".join(p.read_bytes() for p in dependencies)).hexdigest(),
                  python=sys.version, machine=platform.machine(), platform=platform.platform(),
                  repetitions=3, per_client_bytes=LIMIT, seeds=SEEDS, rate_percent=RATES, arms=ARMS)
    if sys.platform == "darwin":
        record["processor"] = check_output(["sysctl", "-n", "machdep.cpu.brand_string"],text=True).strip()
    path = OUT/"run-manifest.json"
    canonical=json.dumps(record, indent=2)+"\n"
    if path.exists() and path.read_text()!=canonical:
        raise RuntimeError("stored run manifest differs; check input or code before resuming")
    path.write_text(canonical)
    return record


def main():
    run_manifest()
    keys, initial, updates = trace.load_bundle()
    mapping={wire(k):int.from_bytes(v,"big") for k,v in zip(keys, initial) if any(v)}
    final = json.loads(gzip.decompress(BUNDLE.read_bytes()))["final"]
    expected_final={wire(bytes.fromhex(x["resolver"][2:]+x["node"][2:])):int(x["value"],16) for x in final if int(x["value"],16)}
    replayed = mapping.copy()
    for ix,val in updates:
        k = wire(keys[ix])
        if any(val):replayed[k]=int.from_bytes(val,"big")
        else:replayed.pop(k,None)
    assert replayed==expected_final
    stored=json.loads(gzip.decompress((OUT/"schedules.json.gz").read_bytes()))
    schedules={(r["seed"],r["rate_percent"]):r["rows"] for r in stored}
    meta=json.loads((OUT/"trace-manifest.json").read_text())
    frozen_hash={(r["seed"],r["rate_percent"]):r["query_sequence_sha256"] for r in meta["scenarios"]}
    path=OUT/"runs.csv"
    rows=list(csv.DictReader(path.open())) if path.exists() else []
    done={(int(x["rep"]),int(x["seed"]),int(x["rate_percent"]),x["arm"]) for x in rows}
    start=time.monotonic()
    for rep in range(3):
        for j,seed in enumerate(SEEDS):
            for h in range(len(RATES)):
                rate=RATES[(h+rep+j)%len(RATES)]
                timeline=schedules[seed,rate]
                expected_trace=hashlib.sha256(json.dumps(timeline,separators=(",",":")).encode()).hexdigest()
                assert expected_trace == frozen_hash[seed,rate]
                events=event_stream(keys,initial,updates,timeline)
                shift=(rep+j+h)%len(ARMS)
                arms=ARMS[shift:]+ARMS[:shift]
                for arm in arms:
                    if (rep,seed,rate,arm) in done:continue
                    res=kernel.run(arm,mapping,events)
                    assert res["queries"]==len(timeline)==512 and res["peak_B"]<=LIMIT
                    assert res["updates"]==5838 and res["sessions"]==8
                    assert res["bytes"]==res["request_B"]+res["reply_B"]
                    assert res["total_ns"]>=res["query_ns"]>0
                    row=dict(rep=rep,seed=seed,rate_percent=rate,schedule_sha256=expected_trace,**res)
                    if rows and (row["initial_root"],row["final_root"])!=(rows[0]["initial_root"],rows[0]["final_root"]):
                        raise RuntimeError("different commitments across replay runs")
                    rows.append(row)
                    done.add((rep,seed,rate,arm))
                    write_rows(path, rows)
                    if len(rows)%5==0:
                        print(f"{len(rows)}/375 rows, {time.monotonic()-start:.1f} seconds", flush=True)
    assert len(done)==len(rows)==375
    for rate in RATES:
        for seed in SEEDS:
            family=[x for x in rows if int(x["rate_percent"])==rate and int(x["seed"])==seed]
            assert len({x["schedule_sha256"] for x in family})==1
            for arm in ARMS:
                group=[x for x in family if x["arm"]==arm]
                assert len(group)==3 and len({tuple(int(x[k]) for k in ("bytes","request_B","reply_B","peak_B")) for x in group})==1


if __name__=="__main__":
    main()
