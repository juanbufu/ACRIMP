"""Reconcile observed ENS address changes and distinguish direct callers from tx senders."""
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from screening.binding_workloads.ens_events import ADDR, DATA, FIRST, MULTI, STOP, VERSION, ZERO, read_pages

OUT = Path(__file__).resolve().parents[2] / "results" / "ens-pilot"


def key(row):
    return row["resolver"], row["node"]


def audit(pages, events, initial, final):
    state = {key(row): row["value"] for row in initial}
    keys = {key(e) for e in events}
    if not keys <= state.keys():
        raise ValueError("missing initial key")
    roots = {}
    for block in pages:
        for trace in block.get("traces", []):
            if not trace["traceAddress"]:
                pos = block["header"]["number"], trace["transactionIndex"]
                roots[pos] = trace["action"].get("from")
    changes = Counter()
    senders = defaultdict(set)
    read_tx = set()
    touched = set()
    for event in events:
        k = key(event)
        value = event["value"]
        previous = state[k]
        if event["kind"] == "read":
            if previous != value:
                raise ValueError(("read mismatch", event["tx"], k))
            sender = roots[event["b"], event["txi"]]
            if not sender:
                raise ValueError("missing root sender")
            senders[event["caller"]].add(sender)
            read_tx.add(event["tx"])
        else:
            tag = ("same_value" if previous == value else
                   "set_from_zero" if previous == ZERO else
                   "clear_to_zero" if value == ZERO else "changed_nonzero")
            changes[tag] += 1
            if previous != value:
                touched.add(k)
            state[k] = value
    final_state = {key(row): row["value"] for row in final}
    if any(state[k] != final_state[k] for k in keys):
        raise ValueError("end-state mismatch")
    return {"accepted_union_keys_compared_at_end": len(keys),
            "accepted_transactions_with_reads": len(read_tx),
            "keys_with_real_address_changes": len(touched),
            "confirmed_write_types": dict(changes),
            "distinct_transaction_senders_on_reads": len(set().union(*senders.values())),
            "distinct_transaction_senders_by_direct_caller": {k: len(v) for k, v in senders.items()}}


def verify_receipts(pages):
    archive = DATA / "archive-check"
    periods = set(range(FIRST, STOP, 5000))
    files = list(archive.glob("logs-*.json"))
    if periods != {int(p.stem[5:]) for p in files}:
        raise ValueError("missing independent log interval")
    expected, observed = set(), set()
    for file in files:
        for log in json.loads(file.read_bytes()):
            assert not log.get("removed", False)
            expected.add((log["blockHash"], log["transactionHash"], int(log["logIndex"], 16),
                          log["address"], tuple(log["topics"]), log["data"]))
    for row in pages:
        for log in row.get("logs", []):
            if log["topics"][0] in (ADDR, MULTI, VERSION):
                observed.add((row["header"]["hash"], log["transactionHash"], log["logIndex"],
                              log["address"], tuple(log["topics"]), log["data"]))
    if observed != expected:
        raise ValueError(("event receipt disagreement", list(expected-observed)[:2], list(observed-expected)[:2]))
    for b, page in ((FIRST,pages[0]),(STOP-1,pages[-1])):
        chain=json.loads((archive / f"block-{b}.json").read_text())
        if chain["hash"] != page["header"]["hash"] or int(chain["timestamp"],16)!=page["header"]["timestamp"]:
            raise ValueError("window boundary differs across sources")
    return len(expected)


def request_summary(path):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    waits = []
    for first, second in zip(records, records[1:]):
        if first.get("status") in {429, 529}:
            waits.append((datetime.fromisoformat(second["utc"]) -
                          datetime.fromisoformat(first["utc"])).total_seconds())
    return {"requests": len(records), "status_counts": dict(Counter(r["status"] for r in records)),
            "indicated_retry_seconds": sorted({r["retry_after"] for r in records if r.get("retry_after")}),
            "minimum_next_request_gap_after_429_or_529_s": min(waits, default=None),
            "minimum_reported_remaining": min((int(r["remaining"]) for r in records if r.get("remaining")), default=None),
            "advertised_limits": sorted({r["limit"] for r in records if r.get("limit")})}


def main():
    pages = read_pages(DATA / "pages")
    events, initial, final = [json.loads((DATA / (name + ".json")).read_bytes())
                              for name in ("events", "initial", "final")]
    result = audit(pages, events, initial, final)
    result["independent_raw_logs_matched"] = verify_receipts(pages)
    for tag, file in (("sqd", "requests.jsonl"), ("archive", "boundary-requests.jsonl"), ("cryptohouse", "ch/requests.jsonl")):
        result[tag] = request_summary(DATA / file)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "window-audit.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
