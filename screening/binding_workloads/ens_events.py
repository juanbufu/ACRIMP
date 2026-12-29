"""Decode the frozen direct ENS resolver trace. Input pages are recorded by the collector."""
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data/raw/ens-pilot"
FIRST, STOP = 18_010_000, 18_060_000
RESOLVERS = {
    "0x4976fb03c32e5b8cfe2b6ccb31c09ba78ebaba41",
    "0x231b0ee14048e9dccd1d247744d114a4eb5e8e63",
}
ADDR = "0x52d7d861f09ab3d26239d492e8968629f95e9e318cf0b73bfddc441522a15fd2"
MULTI = "0x65412581168e88a1e60c6459d7f44ae83ad0832e670826c05a4e2476b57af752"
VERSION = "0xc6621ccb8f3f5a04bb6502154b2caf6adf5983fe76dfef1cfc9c42e3579db444"
ZERO = "0x" + "00" * 20


def address_word(data):
    if len(data) != 32 or any(data[:12]):
        raise ValueError("noncanonical Ethereum address return")
    return "0x" + data[12:].hex()


def decode_log(log, reasons):
    topic, *indexed = log["topics"]
    if topic not in {ADDR, MULTI, VERSION}:
        reasons["other_topics"] += 1
        return None
    if len(indexed) != 1 or len(bytes.fromhex(indexed[0][2:])) != 32:
        raise ValueError("invalid indexed node")
    data = bytes.fromhex(log["data"][2:])
    if topic == ADDR:
        value, source = address_word(data), "AddrChanged"
    elif topic == VERSION:
        if len(data) != 32 or any(data[:24]):
            raise ValueError("invalid resolver version")
        value, source = ZERO, "VersionChanged"
    else:
        if len(data) < 96 or int.from_bytes(data[32:64], "big") != 64:
            raise ValueError("noncanonical multicoin address log")
        if int.from_bytes(data[:32], "big") != 60:
            reasons["AddressChanged_non_ETH"] += 1
            return None
        length = int.from_bytes(data[64:96], "big")
        if length not in (0,20) or len(data) != 96 + (length + 31) // 32 * 32 or any(data[96 + length:]):
            raise ValueError("invalid ETH coin address log")
        value = "0x" + data[96:96 + length].hex() if length else ZERO
        source = "AddressChanged"
    reasons[source] += 1
    return dict(kind="write", node=indexed[0].lower(), resolver=log["address"].lower(),
                value=value, log_index=log["logIndex"], source=source)


def tx_writes(logs, reasons):
    writes = []
    for log in sorted(logs, key=lambda row: row["logIndex"]):
        if log["address"].lower() not in RESOLVERS:
            continue
        write = decode_log(log, reasons)
        if write is None:
            continue
        if writes and write["source"] == "AddrChanged" and writes[-1]["source"] == "AddressChanged":
            prev = writes[-1]
            if (prev["log_index"] + 1 == write["log_index"]
                    and all(prev[k] == write[k] for k in ("node", "resolver", "value"))):
                prev["source"] = "AddressChanged+AddrChanged"
                prev["paired_log_index"] = write["log_index"]
                reasons["duplicate_ETH_notifications"] += 1
                continue
        writes.append(write)
    return writes


def tx_reads(traces, tx, writes, excluded):
    reads = []
    paths = {tuple(t["traceAddress"]): t for t in traces}
    if len(paths) != len(traces):
        raise ValueError("duplicate trace path")
    for path, frame in sorted(paths.items()):
        action = frame.get("action", {})
        resolver = action.get("to", "").lower()
        inputs = action.get("input", "")
        if resolver not in RESOLVERS or not inputs.startswith("0x3b3b57de"):
            continue
        reason = None
        if tx["status"] != 1 or frame.get("error") or frame.get("revertReason"):
            reason = "failed_transaction_or_frame"
        elif action.get("type") not in ("call", "staticcall"):
            reason = "nonordinary_call"
        elif any(path[:n] not in paths for n in range(len(path))):
            reason = "unknown_ancestor"
        elif any(paths[path[:n]].get("error") or paths[path[:n]].get("revertReason")
                 for n in range(len(path))):
            reason = "reverted_ancestor"
        elif len(inputs) != 74 or len((frame.get("result") or {}).get("output") or "") != 66:
            reason = "nonstandard_input_or_return"
        elif writes:
            reason = "intra_transaction_read_write_order_unresolved"
        if reason:
            excluded.append(dict(tx=tx["hash"], path=path, reason=reason))
            continue
        output = bytes.fromhex(frame["result"]["output"][2:])
        reads.append(dict(kind="read", node="0x" + inputs[10:].lower(), resolver=resolver,
                          value=address_word(output), caller=action["from"].lower(),
                          path=list(path)))
    return reads


def read_pages(path):
    cursor = FIRST
    if not path.is_dir():
        raise ValueError(f"missing input pages at {path}")
    rows = []
    for page in sorted(path.glob("*.json"), key=lambda p: int(p.stem)):
        if int(page.stem) != cursor:
            raise ValueError(f"missing, duplicate or unordered pagination at {cursor}: {page}")
        blocks = json.loads(page.read_text())
        numbers = [b["header"]["number"] for b in blocks]
        if not numbers or numbers != sorted(set(numbers)) or not cursor <= numbers[0] <= numbers[-1] < STOP:
            raise ValueError(f"invalid block range in {page}")
        rows.extend(blocks)
        cursor = numbers[-1] + 1
    if cursor != STOP:
        raise ValueError(f"incomplete coverage; next cursor {cursor}, end {STOP}")
    return rows


def decode(blocks):
    events, excluded = [], []
    topics, write_changes, calls, caller_keys = Counter(), Counter(), Counter(), Counter()
    last_value, distinct_read_keys, repeated_values = {}, set(), Counter()
    caller_txs = defaultdict(set)
    read_checks, outer_entrypoints = Counter(), Counter()
    for block in blocks:
        b = block["header"]["number"]
        txs = {x["transactionIndex"]: x for x in block.get("transactions", [])}
        frames, logs = defaultdict(list), defaultdict(list)
        for t in block.get("traces", []):
            frames[t["transactionIndex"]].append(t)
        log_ids = set()
        for log in block.get("logs", []):
            if log["transactionHash"] != txs[log["transactionIndex"]]["hash"] or log["logIndex"] in log_ids:
                raise ValueError("log transaction mismatch or duplicate log position")
            log_ids.add(log["logIndex"])
            logs[log["transactionIndex"]].append(log)
        for i in sorted(frames.keys() | logs.keys()):
            tx = txs[i]
            writes = tx_writes(logs[i], topics)
            if writes and tx["status"] != 1:
                raise ValueError("committed write in unsuccessful transaction")
            reads = tx_reads(frames[i], tx, writes, excluded)
            if reads:
                root = next(t for t in frames[i] if not t["traceAddress"])
                action = root.get("action", {})
                outer_entrypoints[(action.get("to"), (action.get("input") or "")[:10])] += 1
            for e in reads + writes:
                key = (e["resolver"], e["node"])
                value = e["value"]
                if e["kind"] == "read":
                    if key in last_value:
                        if last_value[key] != value:
                            raise ValueError(f"discontinuity in observed address {key} at {tx['hash']}")
                        read_checks["matched_previous_observation"] += 1
                    else:
                        read_checks["first_in_window_without_prior_observation"] += 1
                    caller = e["caller"]
                    calls[caller] += 1
                    caller_txs[caller].add(tx["hash"])
                    caller_keys[caller, key] += 1
                    distinct_read_keys.add(key)
                    repeated_values["zero" if value == ZERO else "nonzero"] += 1
                else:
                    if key not in last_value:
                        change = "unknown_previous"
                    else:
                        change = "confirmed_changed" if value != last_value[key] else "confirmed_unchanged"
                    e["change"] = change
                    write_changes[change] += 1
                last_value[key] = value
                e.update(b=b, txi=i, tx=tx["hash"])
                events.append(e)
    observed_stop = blocks[-1]["header"]["number"] + 1
    counts = {
        "block_range": [FIRST, observed_stop], "covered_blocks": observed_stop - FIRST,
        "planned_block_range": [FIRST, STOP], "window_complete": observed_stop == STOP,
        "included_queries": calls.total(), "included_writes": write_changes.total(),
        "direct_callers": len(calls), "callers_with_2plus": sum(v>1 for v in calls.values()),
        "return_queries_after_first": calls.total() - len(calls),
        "same_caller_distinct_tx_after_first": sum(len(v) - 1 for v in caller_txs.values()),
        "callers_returning_in_a_later_tx": sum(len(v) > 1 for v in caller_txs.values()),
        "distinct_read_keys": len(distinct_read_keys), "read_values": dict(repeated_values),
        "same_caller_same_key_queries_after_first": caller_keys.total() - len(caller_keys),
        "queries_per_caller": dict(calls.most_common()), "write_changes": dict(write_changes),
        "write_notifications": dict(topics), "excluded_read_frames": excluded,
        "address_read_checks": dict(read_checks),
        "transactions_with_queries": len({e["tx"] for e in events if e["kind"] == "read"}),
        "outer_entrypoints_on_accepted_query_txs": [
            {"target": target, "selector": selector, "transactions": count}
            for (target, selector), count in outer_entrypoints.most_common()
        ],
        "distinct_written_keys": len({(e["resolver"], e["node"]) for e in events if e["kind"] == "write"}),
    }
    for side, block in [("first_returned", blocks[0]), ("last_returned", blocks[-1])]:
        header = block["header"]
        counts[side] = [header["number"], header["hash"],
                        datetime.fromtimestamp(header["timestamp"], timezone.utc).isoformat()]
    return events, counts


def main():
    events, summary = decode(read_pages(DATA / "pages"))
    for name, obj in [("events", events), ("summary", summary)]:
        (DATA / (name + ".json")).write_text(json.dumps(obj, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k not in ("queries_per_caller", "excluded_read_frames")}, indent=2))


if __name__ == "__main__":
    main()
