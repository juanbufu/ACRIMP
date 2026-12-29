"""Adapt the frozen Farcaster validator trace, retaining every directory write."""
import gzip
import hashlib
import json
from pathlib import Path

from screening.binding_workloads.caller_pattern_profile import TARGET, validator_calls

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data/raw/farcaster-caller-confirm72h"
OUT = Path(__file__).resolve().parent / "farcaster-reference.tsv.gz"


def export():
    manifest = json.loads((SOURCE / "inputs.json").read_text())
    source = SOURCE / "inputs.tsv"
    with source.open("rb") as raw:
        assert hashlib.file_digest(raw, "sha256").hexdigest() == manifest["input_sha256"]
    calls = validator_calls(SOURCE / "decoded")
    previous = None
    seq = included = writes = switches = 0
    with source.open() as stream, gzip.open(OUT, "wt", compresslevel=1) as out:
        for line in stream:
            fields = line.rstrip("\n").split("\t")
            if fields[0] in {"I", "W"}:
                out.write(line)
                writes += fields[0] == "W"
                continue
            assert fields[0] == "Q"
            seq += 1
            if fields[2] != TARGET:
                continue
            row, pos = calls[seq]
            assert pos == fields[1]
            key = row["q"][0]
            if row["kind"] == "idOf":
                group = "first" if previous is None else "repeat" if previous == key else "switch"
                previous = key
            else:
                assert row["kind"] == "verifyFidSignature" and previous == key
                group = "other"
            fields[3] = group
            included += 1
            switches += group == "switch"
            out.write("\t".join(fields) + "\n")
    assert (seq, included, writes, switches) == (manifest["queries"], 15150, 7515, 1218)


if __name__ == "__main__":
    export()
