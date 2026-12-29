"""Collect mainnet canonical headers for the frozen ENS window, via anonymous S3."""
import hashlib
import json
from datetime import timezone
from pathlib import Path

from collect import FIRST, LAST
from static_s3 import Partition, objects

DEST = Path(__file__).resolve().parent / "ch"
COLUMNS = ["number", "hash", "parent_hash", "timestamp", "transaction_count"]


def save_headers():
    DEST.mkdir(exist_ok=True)
    headers = []
    sources = []
    for date in sorted(objects("blocks")):
        part = Partition("blocks", date)
        dates = []
        for group in part.groups(FIRST, LAST, block_col="number"):
            for row in part.read(group, COLUMNS).to_pylist():
                if FIRST <= row["number"] <= LAST:
                    stamp = row["timestamp"].replace(tzinfo=timezone.utc)
                    epoch = int(stamp.timestamp())
                    dates.append(row["number"])
                    headers.append(dict(block_number=row["number"], block_hash=row["hash"],
                                        parent_hash=row["parent_hash"], timestamp=epoch,
                                        transaction_count=row["transaction_count"]))
        source_ranges = [list(map(int,r.split("-"))) for r in sorted(part.ranges)]
        sources.append(dict(utc_date=date, url=part.url, object_bytes=part.size, 
                            first_block=min(dates), last_block=max(dates), headers=len(dates),
                            column_chunk_ranges=source_ranges))
        print(date, len(dates), flush=True)
    headers.sort(key=lambda h: h["block_number"])
    if len(headers) != LAST - FIRST + 1:
        raise ValueError("unexpected header count")
    for index, row in enumerate(headers):
        if row["block_number"] != FIRST + index or row["transaction_count"] < 0:
            raise ValueError(f"invalid header number or tx count at {index}")
        if any(len(bytes.fromhex(row[k].removeprefix("0x"))) != 32
               for k in ("block_hash","parent_hash")):
            raise ValueError("invalid header hash length")
        if index and (row["parent_hash"] != headers[index-1]["block_hash"]
                      or row["timestamp"] <= headers[index-1]["timestamp"]):
            raise ValueError(f"canonical headers disagree at {index}")
    if len({h["block_hash"] for h in headers}) != len(headers):
        raise ValueError("duplicate canonical hash")
    anchors = DEST.parent / "archive-check"
    for row in (headers[0], headers[-1]):
        anchor = json.loads((anchors / f"block-{row['block_number']}.json").read_text())
        if (anchor["hash"], anchor["parentHash"], int(anchor["timestamp"],16)) != (
                row["block_hash"], row["parent_hash"], row["timestamp"]):
            raise ValueError("S3 differs from independently collected RPC boundary header")
    pre = json.loads((anchors / f"block-{FIRST-1}.json").read_text())
    if pre["hash"] != headers[0]["parent_hash"]:
        raise ValueError("first parent does not match external pre-window anchor")
    temp = DEST / "blocks.jsonl.tmp"
    with temp.open("w") as f:
        for row in headers:
            print(json.dumps(row,separators=(",",":")),file=f)
    meta = dict(source="AWS Public Blockchain Data", dataset="s3://aws-public-blockchain/v1.0/eth/blocks/",
                first=FIRST, last=LAST, count=len(headers), contiguous_parent_links=len(headers)-1,
                independent_anchor_blocks=[FIRST-1,FIRST,LAST], fields=COLUMNS, timestamp_encoding="UTC unix seconds", objects=sources,
                sha256=hashlib.sha256(temp.read_bytes()).hexdigest())
    tmp_meta = DEST / "blocks-s3-provenance.json.tmp"
    tmp_meta.write_text(json.dumps(meta,indent=2) + "\n")
    tmp_meta.replace(DEST / "blocks-s3-provenance.json")
    temp.replace(DEST / "blocks.jsonl")


if __name__ == "__main__":
    save_headers()
