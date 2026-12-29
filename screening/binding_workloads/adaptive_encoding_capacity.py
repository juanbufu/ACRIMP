"""Give the fixed content-only dictionary the entire 1 MiB client opportunity."""

import argparse
import json
import sys

from screening.daily_binding import replay as r
from . import adaptive_encoding_trace as trace, bench


def run(window):
    meta = json.loads((trace.OUT / f"{window}-capture.json").read_text())
    old = r.NodeMemo(True)
    base = meta["peak_cache_B"] - old.cost()
    # Two-byte references allow each alternative size below.
    configs = (4096, 20992, (r.LIMIT - base - 1024) // 33)
    out = []
    for count in configs:
        table = bytearray(count * 32)
        valid = bytearray(count)
        assert count < 65536
        peak = base + sys.getsizeof(table) + sys.getsizeof(valid)
        assert peak <= r.LIMIT
        receiver = bytearray(count * 32)
        can_read = bytearray(count)
        charged = 0
        for point, scopes, raw in trace.bodies(trace.WORK / (window + ".bin")):
            start = r.NodeMemo.offset(raw, point)
            digests = [raw[i : i + 32] for i in range(start, len(raw), 32)]
            bits = bytearray((len(digests) + 7) // 8)
            chunks = []
            for j, d in enumerate(digests):
                slot = int.from_bytes(d[:2], "big") % count
                i = slot * 32
                if valid[slot] and table[i : i + 32] == d:
                    bits[j // 8] |= 1 << (j % 8)
                    chunks.append(r.U16.pack(slot))
                else:
                    table[i : i + 32] = d
                    valid[slot] = 1
                    chunks.append(d)
            packet = r.framed(raw[:start] + bits + b"".join(chunks))
            charged += len(packet)
            read = r.Reader(packet)
            payload = read.frame()
            read.done()
            rd = r.Reader(payload)
            h = rd.take(start)
            mask = rd.take(len(bits))
            recovered = [h]
            for j in range(len(digests)):
                if mask[j // 8] & (1 << (j % 8)):
                    slot = r.U16.unpack(rd.take(2))[0]
                    assert slot < count and can_read[slot]
                    d = bytes(receiver[slot * 32 : (slot + 1) * 32])
                else:
                    d = rd.take(32)
                    slot = int.from_bytes(d[:2], "big") % count
                    can_read[slot] = 1
                    receiver[slot * 32 : (slot + 1) * 32] = d
                recovered.append(d)
            rd.done()
            assert b"".join(recovered) == raw
        out.append(dict(slots=count, peak_B=peak, proof_frames_B=charged))
    bench.write_csv(trace.OUT / f"{window}-capacity.csv", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("window", choices=["72h", "90d"])
    run(p.parse_args().window)
