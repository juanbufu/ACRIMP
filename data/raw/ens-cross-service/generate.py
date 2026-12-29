"""Offline replay trace generator. Run with uv run --no-project --with pyarrow --with pycryptodome."""
import argparse
import csv
import gzip
import hashlib
import io
import json
import random
import re
import struct
import subprocess
import tarfile
import tempfile
from bisect import bisect_left
from collections import Counter, defaultdict
from pathlib import Path

import pyarrow.parquet as pq
from Crypto.Hash import keccak

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE.parent / "ens-archives/gskril/snapshot-2026-10-26"
START, STOP, QUERIES = 18_110_000, 18_160_000, 2048
CONTROLLERS = {
    "launch_2019": ("f0ad5cad05e10572efceb849f6ff0c68f9700455", 7_000_000, "combined"),
    "updated_2019": ("b22c1c159d12461ea124b0deb4b5b93020e6ad16", 7_000_000, "combined"),
    "legacy_2020": ("283af0b28c62c092c9727f1ee09c02ca627eb7f5", 9_380_471, "combined"),
    "wrapped_2023": ("253553366da8546fc250f225fe3d25d0c782303b", 16_925_618, "split"),
}
SIGNATURE = {
    k: keccak.new(data=f"NameRegistered(string,bytes32,address,{args})".encode(),
                  digest_bits=256).digest()
    for k, args in [("combined", "uint256,uint256"), ("split", "uint256,uint256,uint256")]
}
FILE = re.compile(r"data/raw/logs/(\w+)-(\d+)-(\d+)\.parquet")
AUDIT = "data/events.csv.gz"


def read_evidence(cache):
    checks = json.loads((ARCHIVE / "ARCHIVE_VALIDATION.json").read_text())["files_sha256"]
    needed = {AUDIT}
    windows = defaultdict(list)
    for name in checks:
        m = FILE.fullmatch(name)
        if m and m[1] in CONTROLLERS and int(m[2]) < STOP:
            needed.add(name)
            windows[m[1]].append((int(m[2]), int(m[3])))
    for name, (_, floor, _) in CONTROLLERS.items():
        spans = sorted(windows[name])
        if spans[0][0] != floor or spans[-1][1] < STOP or any(a[1] != b[0] for a, b in zip(spans, spans[1:])):
            raise ValueError(f"missing manifest range for {name}")
    missing = needed - {name for name in needed if (cache / Path(name).name).exists()}
    if missing:
        parts = sorted(ARCHIVE.glob("*.tar.gz.part-*"))
        if len(parts) != 6:
            raise ValueError("incomplete archive parts")
        with subprocess.Popen(["cat", *parts], stdout=subprocess.PIPE) as proc:
            try:
                with tarfile.open(fileobj=proc.stdout, mode="r|gz") as archive:
                    for entry in archive:
                        name = entry.name.removeprefix("./")
                        if name in missing:
                            target = cache / Path(name).name
                            with archive.extractfile(entry) as src, target.open("wb") as dest:
                                while chunk := src.read(1 << 20):
                                    dest.write(chunk)
                            missing.remove(name)
                            if not missing:
                                break
            finally:
                proc.stdout.close()
        if missing:
            raise ValueError(f"archive is missing {len(missing)} members")
    for name in sorted(needed):
        path = cache / Path(name).name
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != checks[name]:
                raise ValueError(f"release checksum mismatch for {name}")
    return sorted(needed - {AUDIT})


def raw_hex(x):
    return bytes.fromhex(x.removeprefix("0x")) if isinstance(x, str) else bytes(x)


def projection(paths, cache):
    initial, updates, all_window = {}, [], {}
    columns = ["address", "block_number", "log_index", "transaction_hash", "topic0", "topic1", "topic2"]
    for filename in paths:
        controller, lo, hi = FILE.fullmatch(filename).groups()
        contract, _, schema = CONTROLLERS[controller]
        parquet = pq.ParquetFile(cache / Path(filename).name)
        if not parquet.metadata.num_rows:
            continue
        for batch in parquet.iter_batches(columns=columns):
            for adr, block, idx, tx, topic, label, owner in zip(*(c.to_pylist() for c in batch.columns)):
                if block >= STOP or raw_hex(topic) != SIGNATURE[schema]:
                    continue
                if not int(lo) <= block < int(hi) or raw_hex(adr).hex() != contract:
                    raise ValueError("bad event source")
                label, owner = raw_hex(label), raw_hex(owner)
                if len(label) != 32 or not any(label) or len(owner) != 32 or any(owner[:12]):
                    raise ValueError("incorrect ABI indexed event fields")
                wallet = owner[12:]
                pos = (block, idx)
                if block >= START:
                    if pos in all_window:
                        raise ValueError("duplicate registration")
                    all_window[pos] = (raw_hex(tx).hex(), label.hex())
                if hashlib.sha256(wallet).digest()[0] >= 16:
                    continue
                if block < START:
                    prev = initial.get(wallet)
                    if prev is None or pos > prev[0]:
                        initial[wallet] = (pos, label)
                else:
                    updates.append((block, idx, raw_hex(tx).hex(), wallet, label))
    return {key: value for key, (_, value) in initial.items()}, sorted(updates), all_window


def check_audit(path, all_window):
    remaining = dict(all_window)
    first, last = None, None
    csv.field_size_limit(16 << 20)
    with gzip.open(path, "rt", newline="") as stream:
        for row in csv.DictReader(stream):
            block = int(row["block_number"])
            if block >= STOP:
                break
            if block < START or row["kind"] != "registration":
                continue
            first = first or row["timestamp"]
            last = row["timestamp"]
            expected = row["transaction_hash"].removeprefix("0x"), row["labelhash"].removeprefix("0x")
            if remaining.pop((block, int(row["log_index"])), None) != expected:
                raise ValueError("raw log and release event audit differ")
    if remaining or first is None:
        raise ValueError("incomplete audit range")
    return first, last


def emit(initial, updates, seed, rate):
    state = dict(initial)
    pool = sorted(initial)
    rng = random.Random(seed)
    recent = []
    ix = 0
    hist = Counter()
    dest = HERE / f"ens-s{seed}-switch{rate:02d}.tsv.gz"
    with dest.open("wb") as base, gzip.GzipFile(filename="", mode="wb", fileobj=base, mtime=0) as zipped:
        with io.TextIOWrapper(zipped, encoding="utf8", newline="\n") as out:
            for key in pool:
                print("I", key.hex(), int.from_bytes(initial[key], "big"), sep="\t", file=out)

            def apply(block):
                nonlocal ix
                while ix < len(updates) and updates[ix][0] <= block:
                    this = updates[ix][0]
                    changed = {}
                    while ix < len(updates) and updates[ix][0] == this:
                        _, _, _, wallet, label = updates[ix]
                        changed[wallet] = state[wallet] = label
                        ix += 1
                    values = ",".join(f"{k.hex()}={int.from_bytes(v, 'big')}" for k, v in changed.items())
                    print("W", values, sep="\t", file=out)

            for n in range(QUERIES):
                block = START + ((2*n+1) * (STOP-START)) // (2*QUERIES)
                apply(block)
                switch_draw, hot_draw, pick, pool_draw = (rng.random() for _ in range(4))
                flag = "first" if not recent else "switch" if switch_draw * 100 < rate else "repeat"
                if flag == "repeat":
                    key = recent[0]
                elif flag == "switch" and len(recent) > 1 and hot_draw < .75:
                    others = recent[1:9]
                    key = others[int(pick * len(others))]
                else:
                    # Rank a uniform draw within pool excluding the last key on a switch.
                    if recent:
                        previous = bisect_left(pool, recent[0])
                        rank = int(pool_draw * (len(pool) - 1))
                        key = pool[rank + (rank >= previous)]
                    else:
                        key = pool[int(pool_draw * len(pool))]
                if recent and (flag == "switch") != (key != recent[0]):
                    raise ValueError("incorrect switch classification")
                hist[flag] += 1
                hist["recent_wallet_reuse"] += key in recent
                if key in recent:
                    recent.remove(key)
                recent = [key, *recent[:8]]
                stamp = struct.pack(">III", block, 0xFFFFFFFF, n).hex()
                print("Q", stamp, "ens-history-verifier", flag,
                      f"{key.hex()}={int.from_bytes(state[key], 'big')}", sep="\t", file=out)
            apply(STOP - 1)
    return {"file": dest.name, **hist, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}


def main(cache):
    files = read_evidence(cache)
    initial, updates, all_window = projection(files, cache)
    interval = check_audit(cache / Path(AUDIT).name, all_window)
    details = {"blocks": [START, STOP], "first_last_registration_epoch": interval,
               "real_archive_all_wallet_registration_events": len(all_window),
               "initial_wallets": len(initial), "selected_registration_events": len(updates),
               "distinct_selected_update_wallets": len({r[3] for r in updates}),
               "selected_update_blocks": len({r[0] for r in updates}),
               "real_sources_verified_parquet": len(files), "source_event_csv_checked": True,
               "key_bytes": 20, "value_bytes": 32, "slot_offset": 18,
               "access": "simulated client, real ENS controller registration writes"}
    with (HERE / "registration-events.tsv").open("w") as out:
        print("block", "log_index", "transaction_hash", "wallet", "labelhash", sep="\t", file=out)
        for block, idx, tx, key, val in updates:
            print(block, idx, tx, key.hex(), val.hex(), sep="\t", file=out)
    details["schedules"] = [emit(initial, updates, seed, rate)
                            for seed in (101, 202, 303) for rate in (10, 50, 90)]
    (HERE / "manifest.json").write_text(json.dumps(details, indent=2) + "\n")
    print(json.dumps({k:v for k,v in details.items() if k != "schedules"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--member-cache", type=Path, help="temporary directory outside the repository")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as td:
        cache = args.member_cache or Path(td)
        cache.mkdir(exist_ok=True, parents=True)
        main(cache)
