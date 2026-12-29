"""Count compulsory page transfers with free, unlimited per-caller storage."""

import gzip
import json
from collections import Counter, defaultdict
from hashlib import sha256

from screening.daily_binding import auth, replay

from . import bench, paper_pickle_bench

OUT = paper_pickle_bench.OUT.parent / "supplement-confirmation"


def compulsory_pages():
    with gzip.open(paper_pickle_bench.HOLDOUT / "initial.json.gz", "rt") as source:
        initial = {replay.address(k): v for k, v in json.load(source).items()}
    result = []
    for bits in (8, 12):

        def bucket(k, shift=16 - bits):
            return int.from_bytes(k[:2], "big") >> shift

        pages = defaultdict(dict)
        for k, v in initial.items():
            pages[bucket(k)][k] = v
        versions, seen, counts = {}, set(), Counter()
        for row, caller, changes in paper_pickle_bench.input_rows("new72h"):
            actual = tuple(pages[bucket(k)].get(k, 0) for k in row.q)
            if actual != row.truth:
                raise ValueError(f"page audit mismatch at {row.version().hex()}")
            counts["reads"] += 1
            for index in {bucket(k) for k in row.q}:
                if index not in versions:
                    raw = auth.encode_page(pages[index])
                    if bits == 12 and len(raw) + 2 > 4096:
                        raise ValueError("page no longer fits 4096 bytes")
                    versions[index] = sha256(raw).digest(), len(raw)
                digest, size = versions[index]
                identity = caller, index, digest
                if identity not in seen:
                    counts["first_pages"] += 1
                    counts["min_compact_B"] += size
                    seen.add(identity)
            for edit in changes:
                for k, v in edit:
                    index = bucket(k)
                    if v:
                        pages[index][k] = v
                    else:
                        pages[index].pop(k, None)
                    versions.pop(index, None)
        assert counts["reads"] == 60634
        result.append(
            {
                "address_prefix_bits": bits,
                **counts,
                "min_fixed4096_B": counts["first_pages"] * 4096 if bits == 12 else "",
            }
        )
    bench.write_csv(OUT / "compulsory-pages.csv", result)


if __name__ == "__main__":
    compulsory_pages()
