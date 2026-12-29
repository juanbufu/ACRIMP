"""Audit same-caller Merkle witness reuse on an explicitly projected ENS directory.

The input initial list and ordered read/write list each contain resolver (20 bytes),
node (32 bytes), and value (20 bytes). Queries additionally include caller and
tx. The input producer verifies ordering, query truth, and the initial state.
Selected keys are explicitly recorded in the initial input. Changes outside
this projection cannot affect its root. All initial keys have a leaf, including
keys with a zero address. This static key universe comes from the selected window, independently of cache admission.
Only sibling digest payload is counted. No full ENS or ACRIMP wire result
can be inferred from this projection.
"""
import argparse
import csv
import json
from collections import Counter, OrderedDict
from pathlib import Path

from acrimp.core import MerkleTree, _branch, _leaf
from screening.daily_binding.replay import LIMIT


def field(row, name, length):
    raw = row[name]
    if not isinstance(raw, str) or not raw.startswith("0x"):
        raise ValueError(f"{name} must be hexadecimal")
    value = bytes.fromhex(raw[2:])
    if len(value) != length:
        raise ValueError(f"invalid width for {name}")
    return value


def key(row):
    return field(row, "resolver", 20) + field(row, "node", 32)


class Caller:
    def __init__(self):
        self.nodes = OrderedDict()
        self.previous = {}
        self.previous_received = set()
        self.previous_tx = None
        self.previous_key = None
        self.previous_root = None
        self.seen_keys = set()
        self.seen_txs = set()
        self.queries = 0
        self.peak = 0

    def remember(self, verified):
        # Encoded cache model: uint32 position plus 32 B digest; insertion
        # order encodes LRU order. Virtual metadata for attribution is offline.
        for pos, digest in verified.items():
            if pos == 1:
                continue
            self.nodes[pos] = digest
            self.nodes.move_to_end(pos)
            while len(self.nodes) * 36 + 32 > LIMIT:
                self.nodes.popitem(last=False)
        self.peak = max(self.peak, 32 + len(self.nodes) * 36)


def measure(tree, index, caller):
    """Omit matching siblings, reconstruct the root, then admit verified nodes."""
    pos = tree.base + index
    digest = _leaf(tree.records[index])
    verified = {pos: digest}
    received = set()
    counts = Counter()
    span = 1
    while pos > 1:
        sibling = pos ^ 1
        h = tree.node(sibling)
        # A subtree entirely beyond the last leaf is deterministically padded.
        start = (sibling * span) - tree.base
        if start >= len(tree.records):
            counts["padding"] += 1
        else:
            verified[sibling] = h
            counts["cold"] += 1
            if caller.nodes.get(sibling) == h:
                h = caller.nodes[sibling]
                counts["all_history"] += 1
                if caller.previous.get(sibling) == h:
                    counts["previous_query"] += 1
                    if sibling in caller.previous_received:
                        counts["previous_transmitted"] += 1
            else:
                received.add(sibling)
        digest = _branch(h, digest) if pos & 1 else _branch(digest, h)
        pos //= 2
        span *= 2
        verified[pos] = digest
    if digest != tree.root:
        raise ValueError("reused proof failed root check")
    if counts["cold"] != len(received) + counts["all_history"]:
        raise ValueError("sibling accounting mismatch")
    caller.remember(verified)
    caller.previous = verified
    caller.previous_received = received
    return counts


def audit(initial, events):
    initial_values = {key(row): field(row, "value", 20) for row in initial}
    if len(initial_values) != len(initial):
        raise ValueError("duplicate initial key")
    keys = sorted(initial_values)
    tree = MerkleTree([k + initial_values[k] for k in keys]) if keys else None
    index = {k: i for i, k in enumerate(keys)}
    initial_root = tree.root.hex() if tree else None
    callers = {}
    details = []
    counts = Counter(dict(writes=0, state_changes=0, outside_projection_writes=0))
    last_position = (-1, -1)
    for seq, row in enumerate(events):
        position = (row["b"], row["txi"])
        if position < last_position:
            raise ValueError("nonmonotone source order")
        last_position = position
        k = key(row)
        if row["kind"] == "write" and k not in index:
            counts["outside_projection_writes"] += 1
            continue
        i = index[k]
        value = field(row, "value", 20)
        if row["kind"] == "write":
            counts["writes"] += 1
            counts["state_changes"] += bool(tree.update({i: k + value}))
            continue
        if row["kind"] != "read" or tree.records[i] != k + value:
            raise ValueError(f"query truth mismatch or unsupported operation at event {seq}")
        who = field(row, "caller", 20)
        tx = field(row, "tx", 32)
        if who not in callers:
            callers[who] = Caller()
        session = callers[who]
        siblings = measure(tree, i, session)
        receipt = dict(seq=seq, block=row["b"], transaction_index=row["txi"],
                       path=".".join(map(str, row.get("path", []))),
                       caller="0x" + who.hex(), tx=row["tx"],
                       resolver=row["resolver"], node=row["node"], root=tree.root.hex(),
                       returning=int(session.queries > 0),
                       across_tx=int(session.previous_tx is not None and tx != session.previous_tx),
                       same_previous_key=int(k == session.previous_key),
                       changed_root=int(session.queries > 0 and session.previous_root != tree.root),
                       repeat_key=int(k in session.seen_keys), cold=siblings["cold"],
                       previous_query=siblings["previous_query"],
                       previous_transmitted=siblings["previous_transmitted"],
                       all_history=siblings["all_history"],
                       older_only=siblings["all_history"]-siblings["previous_query"])
        for label in ("returning", "across_tx", "repeat_key", "same_previous_key", "changed_root", "cold", "previous_query",
                      "previous_transmitted", "all_history", "older_only"):
            counts[label] += receipt[label]
        counts["queries_with_previous"] += int(receipt["previous_query"] > 0)
        counts["queries_with_history"] += int(receipt["all_history"] > 0)
        session.queries += 1
        session.seen_keys.add(k)
        session.seen_txs.add(tx)
        session.previous_tx = tx
        session.previous_key = k
        session.previous_root = tree.root
        details.append(receipt)
    by_caller = {}
    by_gap = {kind: Counter() for kind in ("first", "same_transaction", "different_transaction")}
    by_root = {kind: Counter() for kind in ("same_root", "changed_root")}
    for row in details:
        owner = by_caller.setdefault(row["caller"], Counter())
        gap = "first" if not row["returning"] else (
            "different_transaction" if row["across_tx"] else "same_transaction")
        groups = [owner, by_gap[gap]]
        if row["returning"]:
            groups.append(by_root["changed_root" if row["changed_root"] else "same_root"])
        for group in groups:
            group["queries"] += 1
            group["returning"] += row["returning"]
            group["across_tx"] += row["across_tx"]
            group["repeat_key"] += row["repeat_key"]
            group["same_previous_key"] += row["same_previous_key"]
            for kind in ("cold", "previous_query", "previous_transmitted", "all_history", "older_only"):
                group[kind + "_B"] += 32 * row[kind]
    for addr, group in by_caller.items():
        group["distinct_txs"] = len(callers[bytes.fromhex(addr[2:])].seen_txs)
    read_keys = {key(r) for r in events if r["kind"] == "read"}
    write_keys = {key(r) for r in events if r["kind"] == "write"}
    summary = {
        "scope": "fixed sorted observed-key directory; sibling digest payload only",
        "projection_keys": len(index), "distinct_read_keys": len(read_keys),
        "distinct_write_keys": len(write_keys), "read_and_write_keys": len(read_keys & write_keys),
        "queries": len(details), "callers": len(callers),
        "returning_callers": sum(x.queries > 1 for x in callers.values()),
        "cross_transaction_callers": sum(len(x.seen_txs) > 1 for x in callers.values()),
        "distinct_transactions": len({r["tx"] for r in details}),
        "by_previous_query_gap": by_gap,
        "returning_by_root_change": by_root,
        "by_caller": dict(sorted(by_caller.items(), key=lambda item: (-item[1]["queries"], item[0]))),
        "initial_root": initial_root, "final_root": tree.root.hex() if tree else None,
        "max_serialized_cache_B": max((x.peak for x in callers.values()), default=0),
        "cold_sibling_payload_B": 32 * counts["cold"],
        "previous_query_reused_B": 32 * counts["previous_query"],
        "previous_transmitted_reused_B": 32 * counts["previous_transmitted"],
        "older_only_reused_B": 32 * counts["older_only"],
        "history_reused_B": 32 * counts["all_history"],
        **counts,
    }
    return summary, details


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("initial", type=Path, help="JSON list of initial projected rows")
    parser.add_argument("events", type=Path, help="ordered JSON array of verified read/write events")
    parser.add_argument("output", type=Path)
    parser.add_argument("--end", type=Path, help="independent final state at the end block")
    parser.add_argument("--require-union", action="store_true", help="require every and only Q/W keys")
    args = parser.parse_args()
    initial = json.loads(args.initial.read_text())
    events = json.loads(args.events.read_text())
    if args.require_union and {key(row) for row in initial} != {key(row) for row in events}:
        raise ValueError("initial state does not cover exactly the union of read/write keys")
    summary, details = audit(initial, events)
    if args.end is not None:
        end = json.loads(args.end.read_text())
        if {key(row) for row in initial} != {key(row) for row in end}:
            raise ValueError("final state does not cover the same keys as the initial state")
        check, _ = audit(end, [])
        if check["initial_root"] != summary["final_root"]:
            raise ValueError("replayed root differs from the independently read final state")
    summary["end_root_independently_matched"] = args.end is not None
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "reuse-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    with (args.output / "reuse-queries.csv").open("w", newline="") as f:
        if details:
            writer = csv.DictWriter(f, fieldnames=details[0])
            writer.writeheader()
            writer.writerows(details)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
