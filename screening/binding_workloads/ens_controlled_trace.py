"""Frozen, paired synthetic ENS lookups over the real, checked one-week update sequence."""
import gzip
import hashlib
import json
import random
from bisect import bisect_left
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "results/ens-pilot/replay.json.gz"
OUT = ROOT / "results/ens-controlled"
SEEDS = (101, 202, 303, 404, 505)
RATES = (0, 25, 50, 75, 100)
CLIENTS, QUERIES, RECENT = 8, 512, 8
ZERO = bytes(20)


def compact(value):
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def record(row):
    parts = tuple(bytes.fromhex(row[field][2:]) for field in ("resolver", "node", "value"))
    if tuple(map(len, parts)) != (20, 32, 20):
        raise ValueError("noncanonical ENS key/value width")
    return parts[0] + parts[1], parts[2]


@lru_cache(maxsize=1)
def _source():
    raw = BUNDLE.read_bytes()
    data = json.loads(gzip.decompress(raw))
    start, end = (dict(record(row) for row in data[side]) for side in ("initial", "final"))
    keys = tuple(sorted(start))
    if len(keys) != 5716 or set(keys) != set(end) or len(data["initial"]) != len(keys) or len(data["final"]) != len(keys):
        raise ValueError("boundary key universe mismatch")
    index = {key: i for i, key in enumerate(keys)}
    values = tuple(start[key] for key in keys)
    state = list(values)
    updates, block_ends = [], []
    last_position = (-1, -1, -1)
    previous_write_block = None
    changes = reads = 0
    for row in data["events"]:
        key, value = record(row)
        i = index[key]
        pos = row["b"], row["txi"], row.get("log_index", -1)
        if pos < last_position:
            raise ValueError("source order violated")
        last_position = pos
        if row["kind"] == "read":
            if state[i] != value:
                raise ValueError("archived read disagrees with replay")
            reads += 1
            continue
        if row["kind"] != "write":
            raise ValueError("unknown event")
        if previous_write_block is not None and previous_write_block != row["b"]:
            block_ends.append(len(updates))
        previous_write_block = row["b"]
        changes += state[i] != value
        state[i] = value
        updates.append((i, value))
    block_ends.append(len(updates))
    if (len(updates), changes, reads) != (5838, 5834, 39) or state != [end[key] for key in keys]:
        raise ValueError("ENS event or final state reconciliation failed")
    # Lengths fixed: 52B key, 20B value. Commit to the write stream independently of row formatting.
    write_digest = hashlib.sha256(b"".join(keys[i] + value for i, value in updates)).hexdigest()
    audit = dict(
        source_bundle_sha256=hashlib.sha256(raw).hexdigest(), write_sequence_sha256=write_digest,
        keys=len(keys), writes=len(updates), value_changes=changes, no_op_writes=len(updates)-changes,
        confirmed_original_reads_excluded_from_schedule=reads, checked_final_keys=len(keys),
        blocks_with_writes=len(block_ends))
    return keys, values, tuple(updates), tuple(block_ends), audit


def load_bundle():
    """(sorted keys[52B], aligned start values[20B], ordered (key index, value) writes)."""
    return _source()[:3]


def select_outside(rank, recent):
    """Select by rank among ascending key indexes after excluding recent indexes."""
    for blocked in sorted(recent):
        if blocked > rank:
            break
        rank += 1
    return rank


def schedule(seed, rate_percent, keys_count, update_count):
    """Generate shared (number of preceding writes, zero-based client, key index) tuples."""
    keys, _, updates, block_ends, _ = _source()
    if len(keys) != keys_count or len(updates) != update_count or rate_percent not in RATES or seed not in SEEDS:
        raise ValueError("schedule outside the frozen sweep")
    rng = random.Random(seed)
    clients = list(range(CLIENTS))
    rng.shuffle(clients)
    # The first round gives every client one observed key. Each later slot is eligible.
    eligible = list(range(CLIENTS, QUERIES))
    rng.shuffle(eligible)
    chosen = set(eligible[:(QUERIES - CLIENTS) * rate_percent // 100])
    recent = [[] for _ in clients]
    rows = []
    for n in range(QUERIES):
        client = clients[n % CLIENTS]
        window = recent[client]
        # Per-slot randomness independent of branch, RNG consumption and the tested method.
        draw = random.Random(rng.getrandbits(128))
        if n in chosen:
            key = window[draw.randrange(len(window))]
            window.remove(key)
        else:
            key = select_outside(draw.randrange(keys_count - len(window)), window)
        window.insert(0, key)
        del window[RECENT:]
        target = (n + 1) * update_count // QUERIES
        cut = block_ends[bisect_left(block_ends, target)]
        rows.append((cut, client, key))
    return rows


def observed(rows, values, updates):
    state = list(values)
    recent = [[] for _ in range(CLIENTS)]
    seen = [set() for _ in range(CLIENTS)]
    calls = [0] * CLIENTS
    repeats = zero = cursor = 0
    for cut, client, key in rows:
        if cursor > cut:
            raise ValueError("nonmonotonic schedule")
        for i, value in updates[cursor:cut]:
            state[i] = value
        cursor = cut
        zero += state[key] == ZERO
        window = recent[client]
        if key in window:
            repeats += 1
            window.remove(key)
        window.insert(0, key)
        del window[RECENT:]
        seen[client].add(key)
        calls[client] += 1
    if calls != [QUERIES//CLIENTS]*CLIENTS or cursor != len(updates):
        raise ValueError("missing client or window coverage")
    return dict(realized_recent_repeats=repeats, eligible_queries=QUERIES-CLIENTS,
                distinct_queries_across_clients=len(set.union(*seen)), distinct_client_key_pairs=sum(map(len, seen)),
                zero_value_queries=zero, query_sequence_sha256=hashlib.sha256(compact(rows)).hexdigest())


def main():
    keys, values, updates, _, source = _source()
    schedules = []
    manifest = dict(source=source, clients=CLIENTS, queries=QUERIES, recent_distinct_per_client=RECENT,
                    seeds=SEEDS, rates_percent=RATES,
                    columns=["completed_source_writes", "client_id", "sorted_key_index"], scenarios=[])
    for seed in SEEDS:
        shared_slots = None
        for rate in RATES:
            rows = schedule(seed, rate, len(keys), len(updates))
            slots = [(cut, client) for cut, client, key in rows]
            if shared_slots is not None and slots != shared_slots:
                raise ValueError("unpaired query slots")
            shared_slots = slots
            stats = observed(rows, values, updates)
            if 100*stats["realized_recent_repeats"] != rate*stats["eligible_queries"]:
                raise ValueError("realized repeat frequency differs from target")
            schedules.append(dict(seed=seed, rate_percent=rate, rows=rows))
            manifest["scenarios"].append(dict(seed=seed, rate_percent=rate, **stats))
    OUT.mkdir(exist_ok=True)
    (OUT / "schedules.json.gz").write_bytes(gzip.compress(compact(schedules), mtime=0))
    (OUT / "trace-manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
    print(f"{len(schedules)} paired scenarios; {sum(len(s['rows']) for s in schedules)} queries; {source}")


if __name__ == "__main__":
    main()
