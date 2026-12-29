"""Count adjacent reads separated by writes on the two observed identity traces."""
from collections import Counter
import gzip
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
paths = {
    "farcaster": OUT / "farcaster-reference.tsv.gz",
    "ubi-ext": ROOT / "data/raw/cross-service-identity/inputs-ext.tsv.gz",
}


def intervals(path):
    touched = set()
    first = True
    c = Counter()
    with gzip.open(path, "rt") as f:
        for line in f:
            tag, *v = line.rstrip().split("\t")
            if tag == "W":
                touched.update(pair.split("=")[0] for pair in v[0].split(","))
            if tag == "Q":
                key = v[-1].split("=")[0]
                if not first:
                    c["read_pairs"] += 1
                    if touched:
                        c["write_between"] += 1
                        c["read_previously_written_key"] += key in touched
                first = False
                touched.clear()
    return c


if __name__ == "__main__":
    (OUT / "write-read-pattern.json").write_text(json.dumps({tag: intervals(path) for tag,path in paths.items()}, indent=2)+"\n")
