"""Verify CryptoHouse against the SQD prefix and adapt the remaining frozen blocks offline."""
import json

from .ens_events import DATA, FIRST, STOP, RESOLVERS, decode, read_pages


def json_lines(name):
    with (DATA / "ch" / (name + ".jsonl")).open() as src:
        for line in src:
            yield json.loads(line)


def build_archive():
    blocks = {}
    seen_hashes = set()
    tx_counts = {}
    prev_hash = None
    for position, row in enumerate(json_lines("blocks"), FIRST):
        height = int(row["block_number"])
        digest = row["block_hash"].lower()
        ts = int(row["timestamp"])
        if (height != position or height >= STOP or digest in seen_hashes
                or (prev_hash and prev_hash != row["parent_hash"].lower())):
            raise ValueError(f"canonical chain discontinuity at {position}")
        blocks[height] = dict(header=dict(number=height, hash=digest, timestamp=ts))
        tx_counts[height] = int(row["transaction_count"])
        seen_hashes.add(digest)
        prev_hash = digest
    if len(blocks) != STOP - FIRST:
        raise ValueError("missing block headers")

    positions = {}
    seen_txs = set()
    for row in json_lines("txs"):
        height, idx = int(row["block_number"]), int(row["transaction_index"])
        digest = row["transaction_hash"].lower()
        if ((height, idx) in positions or digest in seen_txs or not 0 <= idx < tx_counts[height]
                or blocks[height]["header"]["hash"] != row["block_hash"].lower()):
            raise ValueError(f"invalid transaction {digest}")
        tx = dict(transactionIndex=idx, hash=digest, status=int(row["status"]))
        if tx["status"] not in (0, 1):
            raise ValueError("missing transaction receipt status")
        seen_txs.add(digest)
        positions[height, idx] = tx
        blocks[height].setdefault("transactions", []).append(tx)

    def checked_position(row):
        h, i = int(row["block_number"]), int(row["transaction_index"])
        if (positions[h, i]["hash"] != row["transaction_hash"].lower()
                or blocks[h]["header"]["hash"] != row["block_hash"].lower()):
            raise ValueError(f"wrong tx or block for event at {(h, i)}")
        return h, i

    matching_positions = set()
    for row in json_lines("logs"):
        h, i = checked_position(row)
        matching_positions.add((h, i))
        addr = row["address"].lower()
        if addr not in RESOLVERS:
            raise ValueError("unexpected log emitter")
        blocks[h].setdefault("logs", []).append(dict(logIndex=int(row["log_index"]), transactionIndex=i,
            transactionHash=positions[h, i]["hash"], address=addr, data=row["data"].lower(),
            topics=[t.lower() for t in row["topics"]]))

    def key(row):
        h, i = checked_position(row)
        raw = row["trace_address"]
        path = tuple(int(v) for v in raw.split(",")) if raw else ()
        return h, i, path

    reads = {}
    needed_frames = set()
    for row in json_lines("reads"):
        h, i, path = key(row)
        if ((h, i, path) in reads or row["to_address"].lower() not in RESOLVERS
                or not row["input"].lower().startswith("0x3b3b57de")):
            raise ValueError("duplicate or unselected candidate")
        reads[h, i, path] = row
        matching_positions.add((h, i))
        needed_frames.update((h, i, path[:n]) for n in range(len(path) + 1))
    if matching_positions != set(positions):
        raise ValueError("receipt coverage mismatch")
    included = set()
    for row in json_lines("frames"):
        k = key(row)
        if k not in needed_frames:
            continue
        if k in included or (k in reads and row != reads[k]):
            raise ValueError(f"duplicate or inconsistent frame {k}")
        included.add(k)
        h, i, path = k
        error = row["error"] or (None if int(row["status"]) else "status_failure")
        frame = dict(transactionIndex=i, traceAddress=list(path), type=row["trace_type"],
                     error=error, action=dict(type=row["call_type"], to=(row["to_address"] or "").lower(),
                         input=(row["input"] or "").lower(), **{"from": (row["from_address"] or "").lower()}),
                     result=dict(output=(row["output"] or "").lower()))
        blocks[h].setdefault("traces", []).append(frame)
    if not reads.keys() <= included:
        raise ValueError("missing candidate frames")
    return blocks, len(needed_frames - included)


def projection(blocks):
    # Compare all candidate calls and all logs before filtering for successful reads and ETH writes.
    logs, calls, frames, txs = [], [], [], []
    for b in blocks:
        h = b["header"]["number"]
        for r in b.get("logs", []):
            logs.append((h, r["transactionIndex"], r["logIndex"], r["address"], tuple(r["topics"]), r["data"]))
        for f in b.get("traces", []):
            a = f.get("action", {})
            out = f.get("result", {}).get("output") or ""
            path = tuple(f["traceAddress"])
            failed = bool(f.get("error") or f.get("revertReason"))
            pos = h, f["transactionIndex"], path
            frames.append((*pos, f["type"], failed))
            if a.get("to", "") in RESOLVERS and a.get("input", "").startswith("0x3b3b57de"):
                calls.append((*pos, a.get("type"), a["from"], a["to"], a["input"], out, failed))
        for t in b.get("transactions", []):
            txs.append((h, t["transactionIndex"], t["hash"], t["status"]))
    return dict(logs=logs, calls=calls, frames=frames, txs=txs)


def write_atomically(target, value):
    temp = target.with_suffix(".part")
    temp.write_text(json.dumps(value, separators=(",", ":")))
    temp.replace(target)


def main():
    blocks, missing = build_archive()
    cursor = FIRST
    prefix = []
    # Only files journaled by SQD's collector are used as SQD overlap.
    journal = [json.loads(s) for s in (DATA / "requests.jsonl").read_text().splitlines()]
    for rec in journal:
        if rec["status"] != 200:
            continue
        p = DATA / "pages" / (str(rec["cursor"]) + ".json")
        if rec["cursor"] != cursor:
            raise ValueError("SQD page journal discontinuity")
        rows = json.loads(p.read_bytes())
        nums = [r["header"]["number"] for r in rows]
        if not nums or nums != sorted(set(nums)) or nums[0] < cursor:
            raise ValueError("invalid SQD page")
        prefix.extend(rows)
        cursor = nums[-1] + 1
    if not prefix:
        raise ValueError("missing SQD overlap")
    for b in prefix:
        if blocks[b["header"]["number"]]["header"] != b["header"]:
            raise ValueError(f"SQD block header mismatch {b['header']['number']}")
    independent = list(blocks[h] for h in range(FIRST, cursor))
    report = dict(prefix=[FIRST, cursor], matching_sqd_block_headers=len(prefix),
                  verified_contiguous_block_headers=len(blocks), missing_archive_ancestor_frames=missing)
    archive_projection = projection(independent)
    for name, left in projection(prefix).items():
        right = archive_projection[name]
        if sorted(left) != sorted(right):
            only_sqd = list(set(left) - set(right))
            only_ch = list(set(right) - set(left))
            raise ValueError(f"{name} mismatch, SQD-only={len(only_sqd)} {only_sqd[:1]}, "
                             f"CH-only={len(only_ch)} {only_ch[:1]}")
        report["identical_raw_" + name] = len(left)
    sqd_events, sqd_summary = decode(prefix)
    ch_events, ch_summary = decode(independent)
    if sqd_events != ch_events or sqd_summary["excluded_read_frames"] != ch_summary["excluded_read_frames"]:
        raise ValueError("accepted event/excluded call projection disagrees on SQD overlap")
    report["identical_normalized_reads"] = sqd_summary["included_queries"]
    report["identical_normalized_writes"] = sqd_summary["included_writes"]
    suffix = [blocks[h] for h in range(cursor, STOP)
              if h in (cursor, STOP - 1) or blocks[h].get("transactions")]
    events, summary = decode(prefix + suffix)
    if cursor < STOP:
        write_atomically(DATA / "pages" / (str(cursor) + ".json"), suffix)
    if decode(read_pages(DATA / "pages")) != (events, summary):
        raise ValueError("persisted pages did not round-trip")
    write_atomically(DATA / "overlap.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
