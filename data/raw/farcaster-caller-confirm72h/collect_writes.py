"""Collect a fixed 72h OP IdRegistry holdout following the previous 72h confirmation."""

import gzip
import json
import sys
from pause_events import PAUSE_EVENTS
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = HERE.with_name("farcaster-full")
sys.path.insert(0, str(OLD))
from collect import REG, dump, pull, rpc
from crosscheck import CORE, SECOND
from crosscheck import fetch as second_logs

sys.path.insert(0, str(HERE.with_name("farcaster-daily")))
from trace_endpoints import get_values
from trace_replay import CHANGE, RECOVER, REGISTER, TRANSFER, address

FIRST = 116181850
END = FIRST + 72 * 1800
FIRST_TS = 1707962477
STEP = 6000


def jsonlines(path):
    with gzip.open(path, "rt") as file:
        for line in file:
            yield json.loads(line)


def write_json(name, value):
    (HERE / name).write_text(json.dumps(value, indent=2) + "\n")


def initial():
    previous = HERE.with_name("farcaster-next72h")
    with gzip.open(previous / "initial.json.gz", "rt") as f:
        snapshot = json.load(f)
    for row in jsonlines(previous / "writes.jsonl.gz"):
        for key, value in row["writes"]:
            if value:
                snapshot[key] = value
            else:
                del snapshot[key]
    checked = 0
    for key, value in jsonlines(previous / "final-changed-eth-calls.jsonl.gz"):
        assert snapshot.get(key, 0) == value
        checked += 1
    assert checked == 8905 and len(snapshot) == len(set(snapshot.values())) == 348999
    bounds = json.loads((previous / "coverage.json").read_text())["boundaries"]
    assert int(bounds[1]["number"], 16) == FIRST - 1
    dump(HERE / "initial.json.gz", snapshot)
    return snapshot, bounds[1]["hash"]


def derive(rows, state):
    owners = {v: k for k, v in state.items()}
    highest = max(owners)
    pending = None
    previous = (FIRST - 1, -1)
    for row in rows:
        block, index = int(row["blockNumber"], 16), int(row["logIndex"], 16)
        assert row["address"] == REG and not row["removed"]
        assert FIRST <= block < END and previous < (block, index)
        previous = block, index
        ts = FIRST_TS + (block - FIRST) * 2
        if "blockTimestamp" in row:
            assert int(row["blockTimestamp"], 16) == ts
        tx, topics = row["transactionHash"], row["topics"]
        idx = [index]
        if pending:
            assert topics[0] == TRANSFER and (tx, topics[1:]) == pending[:2]
        if topics[0] in PAUSE_EVENTS:
            assert len(topics) == 1 and len(row["data"]) == 66
            continue
        if topics[0] == REGISTER:
            k, fid = address(topics[1]), int(topics[2], 16)
            assert k not in state and fid == highest + 1
            highest = fid
            kind, edits = "register", [[k, fid]]
            state[k] = fid
            owners[fid] = k
        elif topics[0] == RECOVER:
            pending = tx, topics[1:], index
            continue
        elif topics[0] == TRANSFER:
            a, b, fid = address(topics[1]), address(topics[2]), int(topics[3], 16)
            assert owners[fid] == a and state.pop(a) == fid and b not in state
            state[b] = fid
            owners[fid] = b
            kind, edits = "recover" if pending else "transfer", [[b, fid], [a, 0]]
            if pending:
                idx.insert(0, pending[2])
            pending = None
        elif topics[0] == CHANGE:
            assert int(topics[1], 16) in owners
            continue
        else:
            raise ValueError(topics)
        yield {
            "b": block,
            "txi": int(row["transactionIndex"], 16),
            "i": index,
            "ts": ts,
            "tx": tx,
            "kind": kind,
            "q": [],
            "expected": [],
            "writes": edits,
            "log_indices": idx,
        }
    assert pending is None and len(owners) == len(state) == highest


def main():
    state, previous_hash = initial()
    bounds = [
        rpc("eth_getBlockByNumber", [hex(b), False]) for b in (FIRST, END - 1, END)
    ]
    assert bounds[0]["parentHash"] == previous_hash
    for entry, number in zip(bounds, (FIRST, END - 1, END)):
        assert int(entry["number"], 16) == number
        assert int(entry["timestamp"], 16) == FIRST_TS + 2 * (number - FIRST)
    assert int(rpc("eth_chainId", []), 16) == 10
    spans = [(lo, min(lo + STEP, END) - 1) for lo in range(FIRST, END, STEP)]
    log_path = HERE / "registry-logs.jsonl.gz"
    if not log_path.exists():
        with ThreadPoolExecutor(5) as pool:
            batches = pool.map(lambda span: pull(*span), spans)
            dump(log_path, (r for batch in batches for r in batch), True)
    rows = list(jsonlines(log_path))
    writes = list(derive(rows, state))
    dump(HERE / "writes.jsonl.gz", writes, True)
    print("Decoded", len(rows), "logs,", len(writes), "writes", flush=True)
    metadata = {
        "chain": 10,
        "registry": REG,
        "first": FIRST,
        "end_exclusive": END,
        "start_time_utc": "2024-02-15T02:01:17Z",
        "end_time_utc": "2024-02-18T02:01:17Z",
        "primary": "https://mainnet.optimism.io",
        "initial_members": 348999,
        "final_members": len(state),
        "previous_end_hash": previous_hash,
        "ranges": spans,
        "logs": len(rows),
        "writes": len(writes),
        "counts": dict(Counter(r["kind"] for r in writes)),
        "boundaries": [
            {
                k: b[k]
                for k in ("number", "hash", "parentHash", "stateRoot", "timestamp")
            }
            for b in bounds
        ],
    }
    write_json("coverage.json", metadata)
    with ThreadPoolExecutor(4) as pool:
        secondary = [
            r
            for batch in pool.map(lambda span: second_logs(*span), spans)
            for r in batch
        ]
    assert secondary == [tuple(r[k] for k in CORE) for r in rows]
    keys = sorted({k for w in writes for k, _ in w["writes"]})
    chunks = [keys[i : i + 256] for i in range(0, len(keys), 256)]

    def verify_chunk(chunk):
        observed = get_values(END - 1, chunk)
        assert observed == [state.get(k, 0) for k in chunk]
        return list(zip(chunk, observed))

    with ThreadPoolExecutor(4) as pool:
        verified = pool.map(verify_chunk, chunks)
        dump(
            HERE / "final-changed-eth-calls.jsonl.gz",
            (v for chunk in verified for v in chunk),
            True,
        )
    write_json(
        "write-checks.json",
        {
            "second_gateway": SECOND,
            "matched_logs": len(rows),
            "fields": CORE,
            "final_changed_addresses": len(keys),
            "final_historical_block": END - 1,
            "final_checked_absent": sum(k not in state for k in keys),
        },
    )
    print(
        "Verified",
        len(rows),
        "logs and",
        len(keys),
        "final changed addresses",
        flush=True,
    )


if __name__ == "__main__":
    main()
