"""Audit batch formation opportunities without changing a key or crossing an update."""

import gzip
import json
from collections import Counter

from . import bench, native_long


class Groups:
    def __init__(self, unit):
        self.unit = unit
        self.position = None
        self.keys = set()
        self.calls = self.items = 0
        self.counts = Counter()

    def add(self, row):
        pos = (row["b"], row["txi"]) if self.unit == "tx" else row["b"]
        if pos != self.position:
            self.flush()
        self.position = pos
        self.calls += 1
        self.items += len(row["q"])
        self.keys.update(row["q"])
        if row["writes"] or row.get("tentative") or row.get("undo"):
            self.flush()

    def flush(self):
        if self.calls:
            local = Counter(k[2:4] for k in self.keys)
            self.counts[len(self.keys), max(local.values()), "groups"] += 1
            self.counts[len(self.keys), max(local.values()), "calls"] += self.calls
            self.counts[len(self.keys), max(local.values()), "items"] += self.items
        self.calls = self.items = 0
        self.keys.clear()


def main():
    units = [Groups("tx"), Groups("block")]
    for day in range(90):
        with gzip.open(native_long.DATA / f"{day:02}-reads.jsonl.gz", "rt") as src:
            for line in src:
                row = json.loads(line)
                assert row["q"]
                for u in units:
                    u.add(row)
    out = []
    for u in units:
        u.flush()
        values = []
        for width, density, field in sorted(u.counts):
            if field == "groups":
                values.append(
                    {
                        "unit": u.unit,
                        "unique_keys": width,
                        "max_same_shard": density,
                        "groups": u.counts[width, density, "groups"],
                        "calls": u.counts[width, density, "calls"],
                        "address_items": u.counts[width, density, "items"],
                    }
                )
        assert sum(r["calls"] for r in values) == 577552
        assert sum(r["address_items"] for r in values) == 583378
        out.extend(values)
    bench.write_csv(
        bench.OUT.with_name("adaptive-holdout") / "native-opportunity.csv", out
    )


if __name__ == "__main__":
    main()
