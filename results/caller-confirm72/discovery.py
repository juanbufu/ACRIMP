"""Join the existing discovery-window byte/reuse ledgers to authenticated-query inputs."""
import csv
import gzip
import json
import struct
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RAW = ROOT / "data/raw/farcaster-next72h"
LEDGER = ROOT / "results/fresh72"
TARGET = "0x00000000fc700472606ed4fa22623acf62c60553"


def csv_rows(name):
    with gzip.open(LEDGER / name, "rt") as source:
        return list(csv.DictReader(source))


def byte_summary(rows):
    differences = [q["net"] for q in rows]
    return dict(queries=len(rows), leaf_B=sum(q["leaf"] for q in rows),
                deep_B=sum(q["deep"] for q in rows), net_B=sum(differences),
                wins=sum(n > 0 for n in differences), ties=differences.count(0),
                losses=sum(n < 0 for n in differences),
                gross_saved_B=sum(max(0, n) for n in differences),
                gross_extra_B=sum(max(0, -n) for n in differences))


def analyze():
    reads = []
    for f in sorted((RAW / "decoded").glob("*-reads.jsonl.gz")):
        with gzip.open(f, "rt") as stream:
            for line in stream:
                row = json.loads(line)
                row["day"] = int(f.name[:2]) + 1
                reads.append(row)
    offsets = Counter()
    for seq, (q, b) in enumerate(zip(reads, csv_rows("reuse-queries.csv.gz"), strict=True), 1):
        assert b["position"] == struct.pack(">III", q["b"], q["txi"], q["i"]).hex()
        assert int(b["seq"]) == seq
        offsets[q["caller"]] += 1
        q.update(seq=seq, caller_idx=offsets[q["caller"]],
                 leaf=int(b["leaf_B"]), deep=int(b["deep_B"]), net=int(b["leaf_minus_deep_B"]))
        assert q["leaf"] - q["deep"] == q["net"]
    target = [q for q in reads if q["caller"] == TARGET]
    others = [q for q in reads if q["caller"] != TARGET]
    first, second = target[::2], target[1::2]
    for a,b in zip(first, second, strict=True):
        assert (a["kind"],b["kind"]) == ("idOf","verifyFidSignature")
        assert len(a["q"]) == 1 and a["q"] == b["q"] and a["tx"] == b["tx"]
        assert a["path"][:-1] == b["path"][:-1] and b["seq"] == a["seq"] + 1
    addresses = Counter(q["q"][0] for q in first)
    nodes = [a for a in csv_rows("reuse-nodes.csv.gz") if "0x"+a["caller"] == TARGET]
    hits = [a for a in nodes if int(a["first_direct"]) > 0]
    lags,seconds = [],[]
    categories = Counter()
    hot = addresses.most_common(1)[0][0]
    by_hit = {}
    example=None
    for a in hits:
        sent = reads[int(a["seq"])-1]
        hit = reads[int(a["first_direct"])-1]
        assert hit["caller"] == sent["caller"] == TARGET and len(hit["q"]) == len(sent["q"]) == 1
        gap = hit["caller_idx"]-sent["caller_idx"]
        lags.append(gap)
        seconds.append(hit["ts"]-sent["ts"])
        categories["same_address" if sent["q"] == hit["q"] else "different_address"] += 1
        categories["same_tx" if sent["tx"] == hit["tx"] else "different_tx"] += 1
        categories[hit["kind"]] += 1
        categories["origin_hot" if sent["q"][0] == hot else "origin_other"] += 1
        categories["destination_hot" if hit["q"][0] == hot else "destination_other"] += 1
        by_hit[int(a["first_direct"])] = int(a["group_shadow_B"])
        if example is None and sent["net"] < 0 < hit["net"] and sent["q"] != hit["q"] and int(a["group_size"]) == 1 and hit["net"] == int(a["group_shadow_B"]) and hit["net"]+sent["net"]>0:
            example=dict(send=sent["seq"],later=hit["seq"],frontier=int(a["frontier"]),node=int(a["node"]),
                         sender_key=sent["q"][0],later_key=hit["q"][0],caller_gap=gap,
                         send_deep_leaf=[sent["deep"],sent["leaf"]],later_deep_leaf=[hit["deep"],hit["leaf"]],
                         remove_node_extra_B=int(a["group_shadow_B"]))
    switches = [row for previous,row in zip(first,first[1:]) if previous["q"] != row["q"]]
    repeats = [row for previous,row in zip(first,first[1:]) if previous["q"] == row["q"]]
    cases = defaultdict(list)
    for q in target:
        cases[q["q"][0]].append(q)
    return dict(target=TARGET,target_results=byte_summary(target),others=byte_summary(others),
                days={k:byte_summary([q for q in target if q["day"] == k]) for k in (1,2,3)},
                idOf=byte_summary(first),verifyFidSignature=byte_summary(second),
                idOf_after_address_switch=byte_summary(switches),
                idOf_after_address_repeat=byte_summary(repeats), first_idOf=byte_summary(first[:1]),
                distinct_transactions=len({q["tx"] for q in first}), paired_requests=len(first),addresses=len(addresses),
                top_addresses=[dict(address=k,pairs=n,net_B=sum(x["net"] for x in cases[k])) for k,n in addresses.most_common(10)],
                selections=len(nodes),selecting_queries=len({a["seq"] for a in nodes}),direct_nodes=len(hits),
                first_hit_queries=len(by_hit),shadow_extra_B=sum(by_hit.values()),direct_categories=categories,
                leaf_already_had_hash=sum(int(a["leaf_already_has"]) for a in hits),
                hit_caller_gap_median=median(lags),hit_caller_gap_max=max(lags),hit_time_seconds_median=median(seconds),
                example=example)


if __name__ == "__main__":
    print(json.dumps(analyze(),indent=2))
