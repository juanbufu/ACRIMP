"""Expiry checkpoints from real ENS controller events, with paired synthetic reads."""
import csv
import gzip
import hashlib
import json
import random
import subprocess
import tarfile
import tempfile
from bisect import bisect_left
from collections import Counter
from pathlib import Path

from screening.binding_workloads import ens_controlled_trace as old

ROOT = old.ROOT
ARCHIVE = ROOT / "data/raw/ens-archives/gskril/snapshot-2026-10-26"
RAW = ROOT / "data/raw/three-way-holdout"
OUT = ROOT / "results/three-way-holdout"
START, STOP = 18_060_000, 18_110_000
NAMESPACE = bytes(20)  # Experiment field discriminator. No resolver or contract address is implied.


def archive_events(target):
    expected = json.loads((ARCHIVE / "ARCHIVE_VALIDATION.json").read_text())["files_sha256"]["data/events.csv.gz"]
    parts = sorted(ARCHIVE.glob("*.tar.gz.part-*"))
    if len(parts) != 6:
        raise ValueError("incomplete local evidence archive")
    with subprocess.Popen(["cat", *parts], stdout=subprocess.PIPE) as proc:
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|gz") as archive:
                for member in archive:
                    if member.name.removeprefix("./") == "data/events.csv.gz":
                        digest = hashlib.sha256()
                        with archive.extractfile(member) as src, target.open("wb") as dest:
                            while chunk := src.read(1 << 20):
                                digest.update(chunk)
                                dest.write(chunk)
                        if digest.hexdigest() != expected:
                            raise ValueError("events.csv.gz digest differs from release manifest")
                        return expected
            raise ValueError("missing events.csv.gz")
        finally:
            proc.stdout.close()


def extract(path):
    prior = {}
    events = []
    previous = (-1, -1)
    csv.field_size_limit(16 * 1024 * 1024)
    with gzip.open(path, "rt", newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            pos = int(row["block_number"]), int(row["log_index"])
            if pos <= previous:
                raise ValueError("duplicate or out-of-order block/log position")
            previous = pos
            if pos[0] >= STOP:
                break
            label = bytes.fromhex(row["labelhash"].removeprefix("0x"))
            expiry = int(row["expires"])
            if len(label) != 32 or not 0 < expiry < 2**160 or row["kind"] not in ("registration", "renewal"):
                raise ValueError("invalid label, expiry or controller event")
            if pos[0] < START:
                prior[label] = expiry
            else:
                events.append([*pos, row["transaction_hash"], row["timestamp"], row["kind"], label.hex(), expiry])
    if not events or previous[0] < STOP:
        raise ValueError("incomplete interval")
    labels = sorted({bytes.fromhex(event[5]) for event in events})
    initial = [prior.get(label, 0) for label in labels]
    return dict(labels=[k.hex() for k in labels], initial=initial, events=events)


def source(bundle):
    keys = tuple(NAMESPACE + bytes.fromhex(label) for label in bundle["labels"])
    values = tuple(value.to_bytes(20, "big") for value in bundle["initial"])
    if len(keys) != len(values) or list(keys) != sorted(set(keys)):
        raise ValueError("invalid initial projection")
    ids = {key[20:].hex(): ix for ix, key in enumerate(keys)}
    updates = []
    block_ends = []
    previous = (-1, -1)
    state = list(values)
    changes = 0
    for block, log_index, tx, timestamp, kind, label, expiry in bundle["events"]:
        pos = block, log_index
        if not START <= block < STOP or pos <= previous:
            raise ValueError("event order invalid")
        if updates and block != previous[0]:
            block_ends.append(len(updates))
        ix = ids[label]
        value = expiry.to_bytes(20, "big")
        changes += value != state[ix]
        state[ix] = value
        updates.append((ix, value))
        previous = pos
    block_ends.append(len(updates))
    return keys, values, tuple(updates), tuple(block_ends), tuple(state), changes


def load_bundle():
    """Return 52-byte keys, 20-byte initial values and chronological indexed writes."""
    bundle = json.loads(gzip.decompress((RAW / "expiry-events.json.gz").read_bytes()))
    return source(bundle)[:3]


def schedule(seed, rate, key_count, writes, block_ends):
    # Local form of ens_controlled_trace.schedule: its baked-in source is the old resolver archive.
    rng = random.Random(seed)
    clients = list(range(old.CLIENTS))
    rng.shuffle(clients)
    eligible = list(range(old.CLIENTS, old.QUERIES))
    rng.shuffle(eligible)
    chosen = set(eligible[:len(eligible) * rate // 100])
    recent = [[] for _ in clients]
    rows = []
    for n in range(old.QUERIES):
        client = clients[n % len(clients)]
        window = recent[client]
        draw = random.Random(rng.getrandbits(128))
        if n in chosen:
            key = window[draw.randrange(len(window))]
            window.remove(key)
        else:
            key = old.select_outside(draw.randrange(key_count - len(window)), window)
        window.insert(0, key)
        del window[old.RECENT:]
        target = (n + 1) * writes // old.QUERIES
        cut = block_ends[bisect_left(block_ends, target)]
        rows.append((cut, client, key))
    return rows


def verify_sampler():
    old_keys, _, old_updates, old_blocks, _ = old._source()
    master = json.loads(gzip.decompress((old.OUT / "schedules.json.gz").read_bytes()))
    for s in master:
        ours = schedule(s["seed"], s["rate_percent"], len(old_keys), len(old_updates), old_blocks)
        if old.compact(ours) != old.compact(s["rows"]):
            raise ValueError("generator changed on original ENS schedules")


def main():
    verify_sampler()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "events.csv.gz"
        archive_hash = archive_events(path)
        bundle = extract(path)
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    real_bytes = gzip.compress(old.compact(bundle), mtime=0)
    (RAW / "expiry-events.json.gz").write_bytes(real_bytes)
    keys, values, updates, blocks, final, changes = source(bundle)
    events = bundle["events"]
    schedules, scenarios = [], []
    for seed in old.SEEDS:
        for rate in old.RATES:
            rows = schedule(seed, rate, len(keys), len(updates), blocks)
            info = old.observed(rows, values, updates)
            if 100 * info["realized_recent_repeats"] != rate * info["eligible_queries"]:
                raise ValueError("wrong realized repeat rate")
            schedules.append(dict(seed=seed, rate_percent=rate, rows=rows))
            scenarios.append(dict(seed=seed, rate_percent=rate, **info))
    schedule_bytes = gzip.compress(old.compact(schedules), mtime=0)
    (OUT / "schedules.json.gz").write_bytes(schedule_bytes)
    archive = json.loads((ARCHIVE / "ARCHIVE_VALIDATION.json").read_text())
    manifest = dict(
        source_release="https://github.com/gskril/ens-data/releases/tag/snapshot-2026-10-26",
        archive_member="data/events.csv.gz", archive_member_sha256=archive_hash,
        build_source_commit=archive["source_git_commit"], previous_blocks=[18_010_000, START],
        holdout_blocks_half_open=[START, STOP], real_event_columns=["block_number","log_index","transaction_hash","timestamp","kind","labelhash","expires"],
        target="latest archived .eth controller registration or renewal expiry, or zero for no earlier archived event",
        key_encoding="20 zero bytes (experimental field namespace), then raw .eth labelhash; wire swaps the two",
        value_encoding="recorded Unix-seconds expiry as a 20-byte unsigned integer",
        sample_scope="all labels updated in the holdout; initial value from pre-holdout archive history",
        selected_keys=len(keys), prior_nonzero=sum(map(any, values)), final_nonzero=sum(map(any, final)),
        writes=len(events), changes=changes, event_kinds=dict(Counter(e[4] for e in events)),
        write_transactions=len({e[2] for e in events}), blocks_with_writes=len(blocks),
        first_event_block=events[0][0], last_event_block=events[-1][0],
        first_event_time=events[0][3], last_event_time=events[-1][3],
        real_bundle_sha256=hashlib.sha256(real_bytes).hexdigest(),
        simulation="all reads synthetic, eight independent clients, recent history size eight",
        previous_generator_check="all archived schedules byte-for-byte match",
        schedules_sha256=hashlib.sha256(schedule_bytes).hexdigest(), seeds=old.SEEDS,
        rates_percent=old.RATES, reads_per_scenario=old.QUERIES,
        read_columns=["completed_source_writes", "client_id", "sorted_key_index"], scenarios=scenarios)
    (OUT / "trace-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({k:v for k,v in manifest.items() if k != "scenarios"}, indent=2))


if __name__ == "__main__":
    main()
