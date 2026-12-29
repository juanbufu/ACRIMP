"""Publish a position-checked I/Q/W stream after reconciling the frozen holdout."""
import gzip
import hashlib
import json
import struct
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def rows(path):
    with gzip.open(path, "rt") as stream:
        for line in stream:
            yield json.loads(line)


def pairs(items):
    return ",".join(f"{key.removeprefix('0x')}={value}" for key, value in items)


def main():
    audit = json.loads((HERE / "read-audit.json").read_text())
    writes = json.loads((HERE / "write-checks.json").read_text())
    cov = json.loads((HERE / "coverage.json").read_text())
    assert (audit["first"], audit["last"] + 1) == (cov["first"], cov["end_exclusive"]) == (116052250, 116181850)
    assert writes["matched_logs"] == cov["logs"]
    prior = json.loads((HERE.parent / "farcaster-pickle-holdout" / "coverage.json").read_text())
    assert prior["end_exclusive"] == cov["first"]
    assert prior["boundaries"][2]["hash"] == cov["boundaries"][0]["hash"]
    assert prior["boundaries"][1]["hash"] == cov["boundaries"][0]["parentHash"]
    blocks = {}
    first_ts = int(cov["boundaries"][0]["timestamp"], 16)
    for day in range(3):
        for block in rows(HERE / "days" / f"{day:02}-calls.jsonl.gz"):
            header = block["header"]
            number = header["number"]
            assert cov["first"] <= number < cov["end_exclusive"] and number not in blocks
            assert header["timestamp"] == first_ts + 2 * (number - cov["first"])
            blocks[number] = header["hash"]
    checked_log_blocks = set()
    for event in rows(HERE / "registry-logs.jsonl.gz"):
        number = int(event["blockNumber"], 16)
        assert event["blockHash"] == blocks[number]
        checked_log_blocks.add(number)
    with gzip.open(HERE / "initial.json.gz", "rt") as file:
        state = json.load(file)
    assert len(state) == cov["initial_members"]
    counts, authors, kinds = Counter(), Counter(), Counter()
    answer_digest, source_digest = hashlib.sha256(), hashlib.sha256()
    tmp = HERE / "inputs.tsv.pending"
    prev = b""
    with tmp.open("w", encoding="ascii", newline="\n") as out:
        for key, value in sorted(state.items()):
            out.write(f"I\t{key[2:]}\t{value}\n")
        for day in range(3):
            for q in rows(HERE / "decoded" / f"{day:02}-reads.jsonl.gz"):
                pos = struct.pack(">III", q["b"], q["txi"], q["i"])
                assert pos > prev and cov["first"] <= q["b"] < cov["end_exclusive"]
                prev = pos
                keys, vals, caller = q["q"], q["expected"], q["caller"][2:]
                assert keys and [state.get(k, 0) for k in keys] == vals
                items = list(zip(keys, vals, strict=True))
                out.write(f"Q\t{pos.hex()}\t{caller}\t{caller}\t{pairs(items)}\n")
                answer_digest.update(pos + bytes([len(keys)]))
                source_digest.update(pos + bytes.fromhex(caller) + bytes([len(keys)]))
                for key, v in items:
                    encoded = bytes.fromhex(key[2:])
                    assert len(encoded) == 20
                    answer_digest.update(encoded + v.to_bytes(8, "big"))
                    source_digest.update(encoded)
                authors[caller] += 1
                kinds[q["kind"]] += 1
                counts["queries"] += 1
                counts["key_reads"] += len(keys)
                counts["present_reads"] += sum(v != 0 for v in vals)
                for field in ("writes", "tentative", "undo"):
                    edit = q.get(field, [])
                    if not edit:
                        continue
                    out.write(f"W\t{pairs(edit)}\n")
                    counts[f"{field}_groups"] += 1
                    counts["write_groups"] += 1
                    counts["key_writes"] += len(edit)
                    source_digest.update(bytes([len(edit)]))
                    for key, v in edit:
                        source_digest.update(bytes.fromhex(key[2:]) + v.to_bytes(8, "big"))
                        if v:
                            state[key] = v
                        else:
                            del state[key]
                source_digest.update(b"\0")
    assert counts["queries"] == audit["totals"]["query_count"]
    assert counts["writes_groups"] == cov["writes"]
    assert len(state) == audit["end_bindings"] == cov["final_members"]
    checked = 0
    for k, v in rows(HERE / "final-changed-eth-calls.jsonl.gz"):
        assert state.get(k, 0) == v
        checked += 1
    assert checked == writes["final_changed_addresses"]
    assert dict(sorted(authors.items())) == {k[2:]: v for k, v in audit["caller_counts"].items()}
    manifest = dict(chain_id=10, contract=cov["registry"], block_start=cov["first"], block_end_exclusive=cov["end_exclusive"],
                    start_utc=cov["start_time_utc"], end_exclusive_utc=cov["end_time_utc"], **counts,
                    callers=len(authors), initial_members=cov["initial_members"], final_members=len(state),
                    read_answers_sha256=answer_digest.hexdigest(), benchmark_source_sha256=source_digest.hexdigest(),
                    kinds=dict(kinds), blocks_with_frames=len(blocks), canonical_blocks_with_logs=len(checked_log_blocks),
                    raw_call_frames=audit["totals"]["frames"], independent_final_addresses=checked)
    with tmp.open("rb") as stream:
        manifest["input_sha256"] = hashlib.file_digest(stream,"sha256").hexdigest()
    tmp.replace(HERE / "inputs.tsv")
    (HERE / "inputs.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
