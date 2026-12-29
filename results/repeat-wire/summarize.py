"""Reconcile the two archived fault-free ledgers; positive saved_B favors ACRIMP."""
import csv
import gzip
from collections import Counter, defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parent
LOG = OUT.parent / "cache-lifetime" / "outputs"
VALIDATOR = "00000000fc700472606ed4fa22623acf62c60553"

def rows(arm):
    with gzip.open(LOG / f"{arm}-1d-queries.csv.gz", "rt") as source:
        yield from csv.DictReader(source)

def save(name, headers, data):
    with (OUT / name).open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(headers)
        w.writerows(data)

groups = defaultdict(Counter)
shapes = Counter()
first = {}
for n, (a, b) in enumerate(zip(rows("proofcache"), rows("cmp-router"), strict=True), 1):
    assert int(a["seq"]) == n
    assert all(a[k] == b[k] for k in ("seq", "block", "day", "caller", "type", "cold"))
    ar, ap, br, bp = (int(row[key]) for row in (a, b) for key in ("request_B", "reply_B"))
    tags = ["all", a["type"], "cold" if a["cold"] == "1" else "warm"]
    if a["type"] == "switch" and a["caller"] == VALIDATOR:
        tags.append("signature_service_switch")
    for tag in tags:
        groups[tag].update(n=1, ar=ar, ap=ap, br=br, bp=bp)
    if a["type"] == "repeat":
        assert ar == br + 1
        k = ar, ap, br, bp
        shapes[k] += 1
        first.setdefault(k, n)
assert sum(groups[k]["n"] for k in ("first", "multi", "repeat", "switch")) == groups["all"]["n"] == 66513
assert sum(shapes.values()) == groups["repeat"]["n"] == 30609
assert groups["cold"]["n"] == 160
records = []
for tag in ("all", "switch", "signature_service_switch", "repeat", "first", "multi", "cold", "warm"):
    g = groups[tag]
    a, b = g["ar"] + g["ap"], g["br"] + g["bp"]
    records.append((tag, g["n"], g["ar"], g["ap"], a, g["br"], g["bp"], b, b-a, f"{100*(b-a)/b:.8f}"))
save("scopes.csv", ("scope", "queries", "acrimp_req_B", "acrimp_reply_B", "acrimp_B", "compact_req_B", "compact_reply_B", "compact_B", "saved_B", "saved_pct"), records)
save("repeat-shapes.csv", ("acrimp_req_B", "acrimp_reply_B", "compact_req_B", "compact_reply_B", "queries", "first_seq"), ((*k, count, first[k]) for k, count in shapes.most_common()))
print("Verified", n, "matched reads;", len(shapes), "distinct packet-length pairs for repeats.")
