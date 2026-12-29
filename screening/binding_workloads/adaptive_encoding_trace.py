"""Capture verified proof bodies and their request context for exact paired re-encoding."""

import argparse
import gzip
import json
import struct
from collections import Counter
from pathlib import Path

from screening.daily_binding import auth, replay as r
from . import native_full, policies, rival
from .full90 import initial

WORK = r.ROOT / "work/adaptive-encoding"
OUT = r.ROOT / "results/adaptive-encoding"
RECORD = struct.Struct(">BBI")  # point, number of current shards, proof body length


class CaptureMemo(r.NodeMemo):
    def __init__(self, sink):
        super().__init__(True)
        self.sink = sink
        self.scopes = bytes()
        self.codec_ns = 0

    def encode(self, raw, point=False, dry=False):
        assert not dry
        # For a nonempty point proof the first opened address gives the shard.
        # Empty pages have no sibling digests to encode.
        scopes = raw[12:13] if point else self.scopes
        self.sink.write(RECORD.pack(point, len(scopes), len(raw)) + scopes + raw)
        start = r.NOW()
        packet = super().encode(raw, point=point)
        self.codec_ns += r.NOW() - start
        return packet


class Decoder(r.NodeMemo):
    def __init__(self):
        super().__init__(True)
        self.codec_ns = 0

    def decode(self, wire):
        start = r.NOW()
        raw = super().decode(wire)
        self.codec_ns += r.NOW() - start
        return raw


def long_reads():
    for day in range(90):
        path = native_full.NEW / "decoded" / f"{day:02}-reads.jsonl.gz"
        with gzip.open(path, "rt") as src:
            n = 0
            for line in src:
                d = json.loads(line)
                q = tuple(map(r.address, d["q"]))
                row = r.Row(
                    d["b"],
                    d["txi"],
                    d["i"],
                    d["tx"],
                    d["kind"],
                    q,
                    (),
                    tuple(d["expected"]),
                )
                edits = [
                    tuple((r.address(k), v) for k, v in d[field])
                    for field in ("writes", "tentative", "undo")
                    if d.get(field)
                ]
                yield row, edits
                n += 1
            assert (
                n
                == json.loads(path.with_name(f"{day:02}-audit.json").read_text())[
                    "query_count"
                ]
            )


def capture(window):
    if window == "90d":
        mapping = initial()
        records = long_reads()
    else:
        mapping, rows = r.inputs()
        records = ((row, [row.writes] if row.writes else []) for row in rows)
    begin = r.NOW()
    state = auth.State(mapping)
    del mapping
    build = r.NOW() - begin
    a = Counter(build_ns=build)
    with (WORK / (window + ".bin")).open("wb") as sink:
        begin = r.NOW()
        c = policies.make_client("points", 65535)
        c.memo = Decoder()
        m = CaptureMemo(sink)
        a["setup_ns"] = r.NOW() - begin
        for row, edits in records:
            if row.q:
                m.scopes = bytes(sorted(set(k[0] for k in row.q)))
                result = rival.execute_ref(row, c, m, state, {})
                for field in ("request_B", "reply_B", "client_ns", "server_ns"):
                    a[field] += result[field]
                a["calls"] += 1
            t = r.NOW()
            for updates in edits:
                state.update(updates)
                a["edits"] += 1
            if edits:
                a["updates_ns"] += r.NOW() - t
        a.update(old_codec_ns=c.memo.codec_ns + m.codec_ns, peak_cache_B=c.peak)
    if window == "90d":
        assert (a["calls"], a["request_B"], a["reply_B"]) == (
            577552,
            13692475,
            181693611,
        )
    (OUT / f"{window}-capture.json").write_text(json.dumps(dict(a), indent=2) + "\n")


def bodies(path):
    with Path(path).open("rb") as src:
        while header := src.read(RECORD.size):
            kind, n, length = RECORD.unpack(header)
            scopes, raw = src.read(n), src.read(length)
            if len(raw) != length or len(scopes) != n:
                raise ValueError("incomplete captured proof")
            yield bool(kind), scopes, raw


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("window", choices=["72h", "90d"])
    capture(p.parse_args().window)
