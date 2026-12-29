"""Exact codec comparison on the complete stream of originally verified witnesses."""

import argparse
import json
from collections import Counter

from screening.daily_binding import replay as r
from . import adaptive_encoding as codec, adaptive_encoding_trace as trace, bench


def compare(window):
    old = r.NodeMemo(True)
    sender = codec.Dictionaries()
    receivers = [codec.Dictionaries() for _ in range(4)]
    totals = Counter()
    choices = Counter()
    different = 0
    strictly_better = 0
    small = 0
    for point, scopes, raw in trace.bodies(trace.WORK / (window + ".bin")):
        totals["legacy"] += len(old.encode(raw, point=point)) + 4
        head, nodes = sender.plan(raw, point, scopes)
        sizes = codec.lengths(head, nodes)
        chosen = codec.choose(sizes)
        simple = codec.threshold(nodes)
        different += int(chosen != simple)
        strictly_better += sizes[chosen] < sizes[simple]
        small += len(nodes) <= 16
        for mode, name in enumerate(codec.MODES):
            packet = codec.pack(head, nodes, mode)
            if (
                len(packet) != sizes[mode]
                or receivers[mode].decode(packet, point, scopes, mode) != raw
            ):
                raise AssertionError(("proof mismatch", mode))
            totals[name] += len(packet)
        totals["type"] += sizes[3 if point else 2]
        totals["threshold"] += sizes[simple]
        totals["adaptive"] += sizes[chosen]
        choices["point" if point else "top", codec.MODES[chosen]] += 1
    meta = json.loads((trace.OUT / f"{window}-capture.json").read_text())
    overhead = meta["request_B"] + meta["reply_B"] - totals["legacy"]
    client_bytes = meta["peak_cache_B"] - old.cost() + sender.size()
    assert client_bytes <= r.LIMIT
    rows = [
        dict(
            strategy=k,
            request_B=meta["request_B"],
            proof_frames_B=v,
            total_B=v + overhead,
            calls=meta["calls"],
            frames=sum(choices.values()),
            peak_persistent_B=meta["peak_cache_B"] if k == "legacy" else client_bytes,
        )
        for k, v in totals.items()
    ]
    bench.write_csv(trace.OUT / f"{window}-bytes.csv", rows)
    (trace.OUT / f"{window}-choices.json").write_text(
        json.dumps(
            dict(
                counts={
                    f"{kind}-{mode}": count for (kind, mode), count in choices.items()
                },
                threshold_action_differences=different,
                strictly_cheaper_proofs=strictly_better,
                proofs_at_most_16_nodes=small,
            ),
            indent=2,
        )
        + "\n"
    )
    print(window, rows, flush=True)


def timing(window, strategies, rep):
    summary = []
    for strategy in strategies:
        legacy_send, legacy_recv = r.NodeMemo(True), r.NodeMemo(True)
        sd, rc = codec.Dictionaries(), codec.Dictionaries()
        cpu = total = count = 0
        for point, scopes, raw in trace.bodies(trace.WORK / (window + ".bin")):
            t = r.NOW()
            if strategy == "legacy":
                frame = r.framed(legacy_send.encode(raw, point=point))
                reader = r.Reader(frame)
                restored = legacy_recv.decode(reader.frame())
                reader.done()
            else:
                head, nodes = sd.plan(raw, point, scopes)
                if strategy == "adaptive":
                    mode = codec.choose(codec.lengths(head, nodes))
                elif strategy == "threshold":
                    mode = codec.threshold(nodes)
                elif strategy == "type":
                    mode = 3 if point else 2
                else:
                    mode = codec.MODES.index(strategy)
                frame = codec.pack(head, nodes, mode)
                restored = rc.decode(frame, point, scopes)
            cpu += r.NOW() - t
            if restored != raw:
                raise AssertionError("failed timed proof round trip")
            count += 1
            total += len(frame)
        summary.append(
            dict(
                strategy=strategy,
                rep=rep,
                frames=count,
                proof_frames_B=total,
                codec_ns=cpu,
            )
        )
    bench.write_csv(trace.OUT / f"{window}-timing-{rep}.csv", summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("window", choices=["72h", "90d"])
    p.add_argument("--timing", nargs="+")
    p.add_argument("--rep", type=int, default=0)
    a = p.parse_args()
    if a.timing:
        timing(a.window, a.timing, a.rep)
    else:
        compare(a.window)
