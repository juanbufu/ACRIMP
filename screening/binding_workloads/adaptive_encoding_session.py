"""Deploy the proof codecs over the existing reliable length-framed mirror session."""

import argparse
from collections import Counter

from screening.daily_binding import auth, replay as r
from . import adaptive_encoding as codec
from . import adaptive_encoding_trace as trace, bench, policies, rival
from .full90 import initial


def frame_with_mode(payload):
    # An outer point-response discriminator, when present, stays inside the frame.
    if not payload or payload[-1] > 3 or len(payload) - 1 >= 1 << 30:
        raise ValueError("invalid packed proof")
    return codec.SIZE.pack((payload[-1] << 30) | (len(payload) - 1)) + payload[:-1]


def read_with_mode(reader):
    field = codec.SIZE.unpack(reader.take(4))[0]
    mode, length = divmod(field, 1 << 30)
    return reader.take(length) + bytes([mode])


class SessionMemo:
    def __init__(self, strategy, packed=False):
        self.tables = codec.Dictionaries()
        self.strategy = strategy
        self.packed = packed and strategy in ("adaptive", "threshold")
        if self.packed:
            self.frame_proof = frame_with_mode
            self.read_proof = read_with_mode
        self.scopes = b""
        self.next_is_top = True

    def begin(self, keys):
        self.scopes = bytes(sorted(set(k[0] for k in keys)))
        self.next_is_top = True

    def fixed(self, point):
        if self.strategy == "type":
            return 3 if point else 2
        return codec.MODES.index(self.strategy)

    def encode(self, raw, point=False, dry=False):
        if dry:
            raise ValueError("unsupported speculative proof")
        head, nodes = self.tables.plan(raw, point, self.scopes)
        dynamic = self.strategy in ("adaptive", "threshold")
        if self.strategy == "adaptive":
            mode = codec.choose(codec.lengths(head, nodes))
        elif self.strategy == "threshold":
            mode = codec.threshold(nodes)
        else:
            mode = self.fixed(point)
        body = codec.pack(head, nodes, mode)[4:]
        # Compatibility mode leaves replay.framed unchanged, so the adaptive
        # choice costs a real extra byte. Fixed decoders infer mode locally.
        if self.packed:
            return body + bytes([mode])
        return bytes([mode]) + body if dynamic else body

    def decode(self, packet):
        point = not self.next_is_top
        self.next_is_top = False
        if self.packed:
            if not packet or packet[-1] >= len(codec.MODES):
                raise ValueError("invalid packed representation")
            mode, body = packet[-1], packet[:-1]
        elif self.strategy in ("adaptive", "threshold"):
            if not packet or packet[0] >= len(codec.MODES):
                raise ValueError("invalid proof representation")
            mode, body = packet[0], packet[1:]
        else:
            mode, body = self.fixed(point), packet
        frame = codec.SIZE.pack((mode << 30) + len(body)) + body
        return self.tables.decode(frame, point, self.scopes, mode)


class ServingState(auth.State):
    def top_proof(self, prefixes):
        # Reconstructed from the actually received (and possibly slot-coded)
        # request at the server. No access to client address memory.
        self.active_memo.scopes = bytes(sorted(prefixes))
        return super().top_proof(prefixes)


def run(window, rep, arms, packed=False):
    if window == "90d":
        mapping = initial()
        records = trace.long_reads()
    else:
        mapping, rows = r.inputs()
        records = ((row, [row.writes] if row.writes else []) for row in rows)
    t = r.NOW()
    state = ServingState(mapping)
    build = r.NOW() - t
    del mapping
    sessions = {}
    for name in arms:
        t = r.NOW()
        c = policies.make_client("points", 65535)
        if name == "legacy":
            m = r.NodeMemo(True)
        else:
            m = SessionMemo(name, packed)
            before = c.memo.cost()
            c.memo = SessionMemo(name, packed)
            c.size += c.memo.tables.size() - before
            c.peak = c.size
        assert c.peak <= r.LIMIT
        sessions[name] = (
            c,
            m,
            Counter(setup_ns=r.NOW() - t, peak_B=c.peak, build_ns=build),
        )
    updates = 0
    for i, (row, edits) in enumerate(records):
        if row.q:
            for name in r.round_robin(arms, i + rep):
                c, m, a = sessions[name]
                t = r.NOW()
                if name != "legacy":
                    c.memo.begin(row.q)
                # Legacy accepts this administrative field, but ignores it.
                state.active_memo = m
                setup = r.NOW() - t
                values = rival.execute_ref(row, c, m, state, {})
                a["client_ns"] += setup
                for key in ("request_B", "reply_B", "client_ns", "server_ns"):
                    a[key] += values[key]
                a["calls"] += 1
        if edits:
            t = r.NOW()
            for change in edits:
                state.update(change)
            updates += r.NOW() - t
    out = []
    for name, (_, m, a) in sessions.items():
        total = (
            a["build_ns"] + a["setup_ns"] + a["client_ns"] + a["server_ns"] + updates
        )
        out.append(
            dict(
                strategy=name,
                rep=rep,
                total_B=a["request_B"] + a["reply_B"],
                update_ns=updates,
                total_ns=total,
                **a,
            )
        )
    label = "packed" if packed else "e2e"
    bench.write_csv(trace.OUT / f"{window}-{label}-{rep}.csv", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("window", choices=["72h", "90d"])
    p.add_argument("--rep", type=int, default=0)
    p.add_argument(
        "--arms",
        nargs="+",
        default=["legacy", "position", "type", "threshold", "adaptive"],
    )
    p.add_argument("--packed", action="store_true")
    a = p.parse_args()
    run(a.window, a.rep, a.arms, a.packed)
