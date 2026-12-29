"""Export the frozen query/write-order inputs for the native JMT replay."""
import csv
import gzip
import json
from collections import Counter
from hashlib import file_digest, sha256

from screening.daily_binding import replay as r

from . import independent_replay as usdc
from . import paper_pickle_bench as farcaster

OUT = r.ROOT / "results/native-jmt"
HYBRID = r.ROOT / "results/hybrid-4k"


def source(name):
    if name == "usdc":
        initial, events, digest = usdc.read_inputs()
        with (HYBRID / "smallpage-cached-caller-0.csv").open() as f:
            assert digest == next(csv.DictReader(f))["source_sha256"]
        stream = (
            (row, caller, payer, [changes] if changes else [])
            for row, caller, payer, changes in events
        )
        return initial, stream, digest

    with gzip.open(farcaster.HOLDOUT / "initial.json.gz", "rt") as f:
        initial = {r.address(k): v for k, v in json.load(f).items()}
    stream = (
        (row, caller, caller, changes)
        for row, caller, changes in farcaster.input_rows("new72h")
    )
    with (HYBRID / "farcaster-checks.json").open() as f:
        digest = json.load(f)["trace_sha256"]
    return initial, stream, digest


def pairs(items):
    return ",".join(f"{key.hex()}={v}" for key, v in items)


def export(name):
    mapping, events, source_digest = source(name)
    path = OUT / f"inputs-{name}.tsv"
    initial_count = len(mapping)
    counts = Counter()
    callers, payers = set(), set()
    previous = b""
    trace, answers = sha256(), sha256()
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="ascii", newline="\n") as out:
        for key, v in sorted(mapping.items()):
            assert 0 < v < 2**64
            out.write(f"I\t{key.hex()}\t{v}\n")
        for row, caller, payer, changes in events:
            pos = row.version()
            assert pos > previous
            previous = pos
            if row.q:
                who, owner = r.address(caller), r.address(payer)
                assert tuple(mapping.get(k, 0) for k in row.q) == row.truth
                query = pairs(zip(row.q, row.truth, strict=True))
                out.write(f"Q\t{pos.hex()}\t{who.hex()}\t{owner.hex()}\t{query}\n")
                counts["queries"] += 1
                counts["key_reads"] += len(row.q)
                counts["present_reads"] += sum(v != 0 for v in row.truth)
                callers.add(who)
                payers.add(owner)
                trace.update(pos + who + bytes([len(row.q)]) + b"".join(row.q))
                answers.update(pos + bytes([len(row.q)]))
                for k, v in zip(row.q, row.truth, strict=True):
                    answers.update(k + v.to_bytes(8, "big"))
            for group in changes:
                assert group
                trace.update(bytes([len(group)]))
                counts["write_groups"] += 1
                out.write(f"W\t{pairs(group)}\n")
                for k, v in group:
                    trace.update(k + v.to_bytes(8, "big"))
                    counts["key_writes"] += 1
                    counts["effective_key_writes"] += mapping.get(k, 0) != v
                    if v:
                        mapping[k] = v
                    else:
                        mapping.pop(k, None)
            trace.update(b"\x00")
    if name == "farcaster":
        assert trace.hexdigest() == source_digest
        with gzip.open(farcaster.HOLDOUT / "final-changed-eth-calls.jsonl.gz", "rt") as f:
            checks = 0
            for line in f:
                k, v = json.loads(line)
                assert mapping.get(r.address(k), 0) == v
                checks += 1
        assert checks == 14376
        assert (counts["queries"], counts["key_reads"], counts["write_groups"],
                initial_count, len(callers)) == (60634, 60865, 14246, 326989, 25)
    else:
        assert (counts["queries"], counts["write_groups"], counts["effective_key_writes"],
                initial_count, len(mapping), len(callers), len(payers)) == (20354, 126, 88, 250, 330, 1, 137)
        with gzip.open(usdc.DATA / "final.json.gz", "rt") as f:
            assert mapping == {r.address(k): v for k, v in json.load(f).items()}
    tmp.replace(path)
    with path.open("rb") as f:
        tsv_digest = file_digest(f, "sha256").hexdigest()
    return dict(file=path.name, initial_members=initial_count, final_members=len(mapping),
                callers=len(callers), payers=len(payers), **counts, input_sha256=tsv_digest,
                benchmark_source_sha256=source_digest, read_answers_sha256=answers.hexdigest())


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = [export(name) for name in ("usdc", "farcaster")]
    (OUT / "inputs.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))
