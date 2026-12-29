"""Reconstruct the frozen independent query stream from Ethereum transaction evidence."""

import gzip
import json
import runpy
from collections import Counter

from screening.daily_binding.replay import ROOT

RAW = ROOT / "data/raw/mixed-access"
PAYMENTS = RAW / "batch-q4"
REGISTRY = RAW / "rpc/usdc-q4"
OUT = ROOT / "data/raw/independent-confirmation"


def load(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt") as f:
            return json.load(f)
    return json.loads(path.read_text())


def save(path, body):
    data = gzip.compress(body.encode(), mtime=0)
    path.with_suffix(".tmp").write_bytes(data)
    path.with_suffix(".tmp").replace(path)


def reads():
    decoder = runpy.run_path(RAW / "batch/acquire.py")
    disperse, usdc = decoder["DISPERSE"], decoder["USDC"]
    audited = {r["hash"]: r for r in load(PAYMENTS / "queries-attempted.json")}
    failures = {
        r["hash"]: r for r in load(PAYMENTS / "failed-execution-traces.json.gz")
    }
    positives = {
        r["tx"]: set(r["addresses"]) for r in load(PAYMENTS / "positive-reads.json")
    }
    used = set()
    result = []
    for tx, receipt in load(PAYMENTS / "source-transactions-and-receipts.json.gz"):
        txhash = tx["hash"]
        assert txhash == receipt["transactionHash"] and txhash not in used
        used.add(txhash)
        b, txi = int(tx["blockNumber"], 16), int(tx["transactionIndex"], 16)
        ref = audited[txhash]
        assert (b, txi, tx["blockHash"]) == (
            ref["block"],
            ref["txIndex"],
            ref["blockHash"],
        )
        assert tx["to"] == disperse and tx["from"] == ref["caller"]
        addresses, amounts = decoder["decode"](tx["input"])
        if int(receipt["status"], 16):
            transfers = [
                (
                    "0x" + e["topics"][1][-40:],
                    "0x" + e["topics"][2][-40:],
                    int(e["data"], 16),
                )
                for e in receipt["logs"]
                if e["address"] == usdc and e["topics"][0] == decoder["TRANSFER"]
            ]
            assert transfers == [
                (tx["from"], disperse, sum(amounts[: len(addresses)]))
            ] + [(disperse, a, v) for a, v in zip(addresses, amounts)]
        else:
            failure = failures[txhash]
            assert failure["callTrace"]["to"] == disperse
            checked = [leg["addr"] for leg in failure["failed_receiver_proof"]]
            calls = failure["callTrace"]["calls"][1 : 1 + len(checked)]
            assert (
                checked
                == addresses[: len(checked)]
                == ["0x" + c["input"][34:74] for c in calls]
            )
            assert all(
                c["to"] == usdc and c["input"].startswith("0xa9059cbb") for c in calls
            )
            for leg in failure["failed_receiver_proof"]:
                if leg["error"]:
                    assert leg["packed_storage_read"]
            addresses = checked
        assert (
            ref["legs"] == len(addresses)
            and list(dict.fromkeys(addresses)) == ref["keys"]
        )
        for i, address in enumerate(addresses):
            # Truth is checked independently against the reconstructed registry after sorting.
            value = int(address in positives.get(txhash, ()))
            result.append(
                {
                    "b": b,
                    "txi": txi,
                    "i": i,
                    "tx": txhash,
                    "caller": disperse,
                    "payer": tx["from"],
                    "q": [address],
                    "expected": [value],
                    "writes": [],
                }
            )
    assert used == set(audited) and set(failures) == {
        r["hash"] for r in audited.values() if r["result"] != "success"
    }
    return result


def writes():
    audited = load(REGISTRY / "updates.json")
    chunks = {}
    for path in sorted((REGISTRY / "chunks").glob("*.json")):
        part = load(path)
        chunks.setdefault((part["lo"], part["hi"]), []).append(part)
    starts = [
        load(RAW / f"rpc/usdc/0-{i}.json")["result"][0]["topics"][0] for i in (0, 1)
    ]
    events = []
    next_block = 23479244
    for (lo, hi), pair in sorted(chunks.items()):
        assert lo == next_block and len(pair) == 2 and pair[0]["url"] != pair[1]["url"]
        next_block = hi + 1
        versions = []
        for source in pair:
            batch = []
            for log in source["rows"]:
                b = int(log["blockNumber"], 16)
                assert (
                    lo <= b <= hi
                    and not log.get("removed")
                    and log["topics"][0] in starts
                )
                batch.append(
                    (
                        b,
                        int(log["transactionIndex"], 16),
                        int(log["logIndex"], 16),
                        log["transactionHash"],
                        log["blockHash"],
                        "0x" + log["topics"][1][-40:],
                        int(log["topics"][0] == starts[0]),
                    )
                )
            versions.append(sorted(batch))
        assert versions[0] == versions[1]
        for b, txi, i, tx, _, key, v in versions[0]:
            events.append(
                {
                    "b": b,
                    "txi": txi,
                    "i": i,
                    "tx": tx,
                    "q": [],
                    "expected": [],
                    "writes": [[key, v]],
                }
            )
    assert next_block == 24136053
    assert [(e["b"], e["txi"], e["i"], e["tx"], *e["writes"][0]) for e in events] == [
        (
            r["block"],
            r["tx_index"],
            r["log_index"],
            r["tx"],
            r["address"],
            int(r["add"]),
        )
        for r in audited
    ]
    return events


def main():
    initial = load(REGISTRY / "initial.json")
    assert initial == load(RAW / "rpc/usdc-september/final.json")
    read, write = reads(), writes()
    assert not {r["tx"] for r in read} & {r["tx"] for r in write}
    order = lambda r: (r["b"], r["txi"], r["i"])
    records = sorted(read + write, key=order)
    assert len({order(r) for r in records}) == len(records)
    state = set(initial)
    changes = 0
    for row in records:
        if row["q"]:
            assert row["expected"] == [int(row["q"][0] in state)]
        else:
            k, value = row["writes"][0]
            changes += (k in state) != bool(value)
            (state.add if value else state.discard)(k)
    assert sorted(state) == load(REGISTRY / "final.json")
    # Compare against archived historical contract calls from both endpoints at quarter end.
    endpoints = {}
    for batch in load(REGISTRY / "state-audit.json"):
        if batch["block"] == 24136052:
            endpoints.setdefault(batch["url"], {}).update(batch["results"])
    assert len(endpoints) == 2 and all(
        {k for k, v in m.items() if v} == state for m in endpoints.values()
    )
    tx_counts = Counter(r["tx"] for r in read)
    report = {
        "blocks": [23479244, 24136052],
        "queries": len(read),
        "payment_txs": len(tx_counts),
        "direct_callers": len({r["caller"] for r in read}),
        "payers": len({r["payer"] for r in read}),
        "repeated_recipient_legs_within_payment": len(read)
        - len({(r["tx"], r["q"][0]) for r in read}),
        "positive_reads": sum(r["expected"][0] for r in read),
        "admin_events": len(write),
        "changed_events": changes,
        "initial": len(initial),
        "final": len(state),
        "failed_payment_txs": len(load(PAYMENTS / "failed-read-coverage.json")),
    }
    assert (len(read), len(write), changes, len(tx_counts)) == (20354, 126, 88, 552)
    OUT.mkdir(exist_ok=True)
    save(OUT / "initial.json.gz", json.dumps(dict.fromkeys(initial, 1)))
    save(OUT / "final.json.gz", json.dumps(dict.fromkeys(sorted(state), 1)))
    save(
        OUT / "events.jsonl.gz",
        "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records),
    )
    (OUT / "audit.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    main()
