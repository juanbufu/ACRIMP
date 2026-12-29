"""Rebuild both arms, then audit and archive their three fresh interleaved replays."""
import csv
import gzip
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
BASE = ROOT / "results/cache-lifetime"
INPUT = ROOT / "work/cache-lifetime/inputs.tsv"
WORK = ROOT / "work/native-iavl"
SRC = ROOT / "screening/native_iavl"
META = json.loads((BASE / "data-manifest.json").read_text())
ENV = dict(os.environ, PYTHONHASHSEED="0", GOMAXPROCS="1", PYTHONPATH=str(ROOT))


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(name, data):
    (OUT / name).write_text(json.dumps(data, indent=2) + "\n")


def crimp(rep):
    sys.path.insert(0, str(BASE))
    import replay
    replay.OUT = WORK
    initial, events = replay.fresh72_replay.load_trace(INPUT)
    replay.run(initial, events, META, "proofcache", 1, rep)


def audit_wire(path, native):
    req = reply = n = 0
    days = set()
    wire = hashlib.sha256()
    opener = path.open if native else lambda mode: gzip.open(path, mode)
    with opener("rt") as f, INPUT.open() as tsv:
        oracle = (line.rstrip().split("\t") for line in tsv if line.startswith("Q\t"))
        for row, (_, pos, who, _, _) in zip(csv.DictReader(f), oracle, strict=True):
            n += 1
            block = int(pos[:8], 16)
            day = (block - META["block_start"]) // META["blocks_per_day"]
            assert int(row["day"]) == day
            if native:
                assert row["position"] == pos
            else:
                assert int(row["seq"]) == n and row["caller"] == who and int(row["block"]) == block
            a, b = int(row["request_B"]), int(row["reply_B"])
            assert a > 0 and b >= 0
            req += a
            reply += b
            days.add(day)
            wire.update(a.to_bytes(4, "big") + b.to_bytes(4, "big"))
    assert days == set(range(30)) and n == META["queries"]
    return req, reply, wire.hexdigest()


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    assert sha(INPUT) == META["input_sha256"]
    subprocess.run(["go", "test", "./..."], cwd=SRC, check=True, env=ENV)
    subprocess.run(["go", "build", "-o", WORK / "iavl", "."], cwd=SRC, check=True, env=ENV)
    archive = json.loads((BASE / "outputs/proofcache-1d-r0.json").read_text())
    runs = []
    native_runs = []
    cpu_diff = []
    for rep in range(3):
        order = ["iavl", "crimp"] if rep == 1 else ["crimp", "iavl"]
        cpu = {}
        for arm in order:
            print(f"rep={rep} arm={arm}", flush=True)
            if arm == "crimp":
                subprocess.run([sys.executable, __file__, "--crimp", str(rep)], env=ENV, check=True, cwd=ROOT)
                d = json.loads((WORK / f"proofcache-1d-r{rep}.json").read_text())
                for k in ("root", "roots_answers_sha256", "wire_sha256", "full", "peak_B", "purges", "writes"):
                    assert d[k] == archive[k], k
                agg = d["stats"]["all"]
                req, reply = agg["request_B"], agg["reply_B"]
                assert req == archive["stats"]["all"]["request_B"] and reply == archive["stats"]["all"]["reply_B"]
                if rep == 0:
                    assert audit_wire(WORK / "proofcache-1d-queries.csv.gz", False) == (req, reply, d["wire_sha256"])
                compact = {k:v for k,v in d.items() if k!="stats"}
                compact["all"] = agg
                save(f"crimp-r{rep}.json", compact)
                cache = d["peak_B"]
                query = agg["query_ns"]
            else:
                ledger = WORK / "iavl-queries.csv"
                raw = subprocess.check_output([WORK / "iavl", "-input", INPUT, "-ledger", ledger], cwd=ROOT, env=ENV)
                d = json.loads(raw)
                req, reply, wire = audit_wire(ledger, True)
                assert (d["request_B"], d["reply_B"], d["bytes"]) == (req, reply, req+reply)
                assert d["queries"] == META["queries"] and d["key_reads"] == META["key_reads"] and d["write_groups"] == META["write_groups"]
                assert d["answer_digest"] == META["read_answers_sha256"]
                cache = d["peak_client_B"]
                assert 0 < cache <= 1048576
                d["wire_sha256"] = wire
                for k in ("bytes", "wire_sha256", "root_digest", "initial_root", "final_root", "exact_hits", "op_refs", "peak_client_B"):
                    if rep: assert d[k] == native_runs[0][k], k
                if not rep:
                    with ledger.open("rb") as src, gzip.GzipFile(str(OUT/"iavl-queries.csv.gz"),"wb",mtime=0) as dest:
                        shutil.copyfileobj(src, dest)
                native_runs.append(d)
                save(f"iavl-r{rep}.json", d)
                query = d["query_ns"]
            cpu[arm] = d["total_ns"]
            runs.append(dict(rep=rep, order=order.index(arm)+1, arm=arm, queries=META["queries"],
                             request_B=req, reply_B=reply, total_B=req+reply, peak_client_B=cache,
                             query_ns=query, total_ns=cpu[arm]))
        cpu_diff.append(cpu["crimp"] - cpu["iavl"])
    with (OUT/"runs.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=runs[0]); writer.writeheader(); writer.writerows(runs)
    n = native_runs[0]["bytes"]
    c = archive["stats"]["all"]["request_B"] + archive["stats"]["all"]["reply_B"]
    src_hashes = {str(p.relative_to(ROOT)):sha(p) for p in sorted(SRC.iterdir()) if p.suffix in (".go",".mod",".sum")}
    save("summary.json",dict(trace_sha256=sha(INPUT), answers_sha256=META["read_answers_sha256"],
        queries=META["queries"],key_reads=META["key_reads"],write_groups=META["write_groups"],
        crimp_B=c, iavl_B=n, saved_B=n-c, saved_percent=100*(n-c)/n,
        crimp_median_cpu_s=statistics.median(r["total_ns"] for r in runs if r["arm"]=="crimp")/1e9,
        iavl_median_cpu_s=statistics.median(r["total_ns"] for r in runs if r["arm"]=="iavl")/1e9,
        cpu_deltas_s=[v/1e9 for v in cpu_diff], median_paired_cpu_delta_s=statistics.median(cpu_diff)/1e9,
        iavl_wire_sha256=native_runs[0]["wire_sha256"], crimp_wire_sha256=archive["wire_sha256"],
        host=platform.platform(),python=sys.version.split()[0],go=subprocess.check_output(["go","version"],text=True).strip(),
        GOMAXPROCS=1, source_sha256=src_hashes))
    print((OUT/"summary.json").read_text())


if __name__=="__main__":
    if sys.argv[1:2] == ["--crimp"]:
        crimp(int(sys.argv[2]))
    else:
        main()
