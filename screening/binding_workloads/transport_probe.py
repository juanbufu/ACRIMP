"""Measure TCP delivery of sampled, authenticated application frames with user-space pacing."""

import argparse
import csv
import gzip
import json
import math
import random
import socket
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from screening.daily_binding import replay as r

from . import adaptive_fused, bench
from . import paper_pickle_bench as replay

OUT = r.ROOT / "results/performance-profile"
WIRE = r.ROOT / "work/perf-transport-wire.json.gz"
ARMS = replay.ARMS
LINKS = (("loopback", 0, 0), ("1mbps-4ms", 1, 4), ("10mbps-10ms", 10, 10))
COUNT = 60634
SIZE = 256
REPS = 3
SEED = 20261106


def sample_ids():
    rng = random.Random(SEED)
    return [
        rng.randrange(i * COUNT // SIZE, (i + 1) * COUNT // SIZE) for i in range(SIZE)
    ]


def capture():
    """Observe the two original wire buffers only for the predetermined row IDs."""
    out = {}
    selected = set(sample_ids())
    execute = adaptive_fused.execute
    calls = 0

    def observed(*args):
        nonlocal calls
        index, slot = divmod(calls, len(ARMS))
        calls += 1
        if index not in selected:
            return execute(*args)
        arm = r.round_robin(ARMS, index)[slot]

        def received(frame, event, value):
            if (
                event == "return"
                and frame.f_code is execute.__code__
                and value is not None
            ):
                req = frame.f_locals["request"]
                reply = frame.f_locals["packet"]
                assert len(req) == value["request_B"] and len(reply) == value["reply_B"]
                out.setdefault(index, {})[arm] = [req.hex(), reply.hex()]

        sys.setprofile(received)
        try:
            return execute(*args)
        finally:
            sys.setprofile(None)

    WIRE.parent.mkdir(exist_ok=True)
    with (
        TemporaryDirectory() as temp,
        patch.object(replay, "OUT", Path(temp)),
        patch.object(adaptive_fused, "execute", observed),
    ):
        replay.run("new72h", 0)
    assert calls == COUNT * len(ARMS) and set(out) == selected
    assert all(set(arms) == set(ARMS) for arms in out.values())
    with gzip.open(WIRE, "wt") as f:
        json.dump(out, f)


def load_wire():
    with gzip.open(WIRE, "rt") as f:
        data = json.load(f)
    wires = {
        (int(i), arm): tuple(bytes.fromhex(v) for v in both)
        for i, arms in data.items()
        for arm, both in arms.items()
    }
    for i in sample_ids():
        assert wires[i, "pickle-demand"] == wires[i, "compact-frontier"]
    return wires


def check_lengths():
    wires = load_wire()
    tested = set()
    with gzip.open(OUT / "timing-new72h-0.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            key = int(row["query_id"]), row["arm"]
            if key in wires:
                assert tuple(map(len, wires[key])) == (
                    int(row["request_B"]),
                    int(row["reply_B"]),
                )
                tested.add(key)
    assert tested == set(wires)


def receive(sock, count):
    parts = bytearray()
    while len(parts) < count:
        block = sock.recv(count - len(parts))
        if not block:
            raise EOFError("partial TCP frame")
        parts.extend(block)
    return parts


def send(sock, data, rate, rtt):
    if not rate:
        sock.sendall(data)
        return
    start = time.perf_counter()
    for i in range(0, len(data), 1460):
        end = min(i + 1460, len(data))
        deadline = start + rtt / 2000 + end * 8 / (rate * 1_000_000)
        remaining = deadline - time.perf_counter()
        if remaining > 0:
            time.sleep(remaining)
        sock.sendall(data[i:end])


def jobs(wires, rep):
    ids = sample_ids()
    for j, i in enumerate(ids):
        # Rotate and reverse orders to reduce within-group ordering effects.
        order = list(r.round_robin(ARMS, j + rep))
        if (j + rep) % 2:
            order.reverse()
        for arm in order:
            yield i, arm, *wires[i, arm]
        # One-byte control has an observable TCP request and response.
        if j % 16 == 0:
            for size in (1, 4096):
                yield i, "cal-" + str(size), b"q", b"a" * size


def measure(sequence, rate, rtt, callback):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        errors = []

        def server():
            try:
                with listener.accept()[0] as conn:
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    conn.settimeout(10)
                    for _, _, req, reply in sequence:
                        if receive(conn, len(req)) != req:
                            raise ValueError("request changed in transit")
                        send(conn, reply, rate, rtt)
            except (OSError, ValueError, EOFError) as exc:
                errors.append(exc)

        thread = Thread(target=server, daemon=True)
        thread.start()
        with socket.create_connection(listener.getsockname(), timeout=10) as client:
            client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for i, arm, req, reply in sequence:
                start = time.perf_counter_ns()
                send(client, req, rate, rtt)
                got = receive(client, len(reply))
                elapsed = time.perf_counter_ns() - start
                if got != reply:
                    raise ValueError("reply changed in transit")
                callback(i, arm, req, reply, elapsed)
        thread.join()
        if errors:
            raise errors[0]


def probe():
    wires = load_wire()
    results = []
    for rep in range(REPS):
        for link, rate, rtt in r.round_robin(LINKS, rep):

            def save(i, arm, req, reply, elapsed, *, link=link, rep=rep):
                results.append(
                    {
                        "link": link,
                        "rep": rep,
                        "query_id": i,
                        "arm": arm,
                        "request_B": len(req),
                        "reply_B": len(reply),
                        "elapsed_ns": elapsed,
                    }
                )

            sequence = list(jobs(wires, rep))
            measure(sequence, rate, rtt, save)
            print(rep, link, len(sequence), flush=True)
    bench.write_csv(OUT / "transport-observations.csv", results)


def summary():
    with (OUT / "transport-observations.csv").open() as f:
        rows = list(csv.DictReader(f))
    groups = defaultdict(list)
    for row in rows:
        groups[row["link"], row["rep"], row["arm"]].append(int(row["elapsed_ns"]) / 1e6)
    result = []
    for (link, rep, arm), values in groups.items():
        values.sort()
        result.append(
            {
                "link": link,
                "rep": rep,
                "arm": arm,
                "observations": len(values),
                "mean_ms": statistics.mean(values),
                "p50_ms": statistics.median(values),
                "p95_ms": values[math.ceil(0.95 * len(values)) - 1],
            }
        )
    bench.write_csv(OUT / "transport-by-run.csv", result)

    by_id = {(r["link"], int(r["rep"]), r["arm"], int(r["query_id"])): r for r in rows}
    assert len(by_id) == len(rows) == len(LINKS) * REPS * (SIZE * len(ARMS) + 32)
    paired = []
    ids = sample_ids()
    for link, _, _ in LINKS:
        for arm in ARMS:
            for rep in range(REPS):
                pairs = [
                    (by_id[link, rep, "compact-deep", i], by_id[link, rep, arm, i])
                    for i in ids
                ]
                diff = [
                    (int(a["elapsed_ns"]) - int(b["elapsed_ns"])) / 1e6
                    for a, b in pairs
                ]
                sample_bytes = sum(
                    int(b["request_B"]) + int(b["reply_B"]) for a, b in pairs
                )
                changed = [
                    v for v, (a, b) in zip(diff, pairs) if a["reply_B"] != b["reply_B"]
                ]
                null = [
                    v for v, (a, b) in zip(diff, pairs) if a["reply_B"] == b["reply_B"]
                ]
                paired.append(
                    {
                        "link": link,
                        "rep": rep,
                        "arm": arm,
                        "sample_B": sample_bytes,
                        "different_reply_size": len(changed),
                        "deep_minus_arm_mean_ms": statistics.mean(diff),
                        "different_size_mean_ms": statistics.mean(changed)
                        if changed
                        else "",
                        "equal_size_mean_ms": statistics.mean(null) if null else "",
                    }
                )
    bench.write_csv(OUT / "transport-paired.csv", paired)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("capture", "check", "probe", "summary"))
    mode = parser.parse_args().mode
    {"capture": capture, "check": check_lengths, "probe": probe, "summary": summary}[
        mode
    ]()
