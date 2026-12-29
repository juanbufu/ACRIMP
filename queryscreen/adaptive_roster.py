"""Transport one authenticated roster across exact queries using a one-roster cache."""
from bisect import bisect_left
from dataclasses import dataclass, field
import gzip

from queryscreen import adaptive_bench as bench
from queryscreen.bootstrap import addr, hash_bytes, key, unpack_keys
from queryscreen.roster_wire import apply_patch, encode_patch


@dataclass(frozen=True, slots=True)
class RosterState:
    keys: tuple
    digest: str = field(init=False)

    def __post_init__(self):
        if not isinstance(self.keys, tuple) or any(type(k) is not bytes or len(k) != 20 for k in self.keys):
            raise ValueError("roster cache requires immutable addresses")
        if any(a >= b for a, b in zip(self.keys, self.keys[1:])):
            raise ValueError("roster is not strictly ordered")
        object.__setattr__(self, "digest", hash_bytes(b"".join(self.keys)))


def prefer_delta(old, query):
    """Estimate membership overlap with at most 32 sorted lookups, before diff/encoding."""
    q, n = len(query.keys), len(old.keys)
    if not q or not n or len(query.packet) <= 42:
        return False
    samples = min(32, q)
    overlap = 0
    for i in range(samples):
        k = query.keys[(2*i + 1)*q // (2*samples)]
        j = bisect_left(old.keys, k)
        overlap += j < n and old.keys[j] == k
    kept = min(q * overlap / samples, n)
    # A new identifier costs 20 B. Rank gaps usually fit in one byte before gzip.
    # The 32 B prior digest and compressed payload headers are transfer costs.
    estimated = 60 + 20*(q-kept) + (n-kept)
    return estimated < 1 + len(query.packet)


class RosterTransfer:
    def __init__(self, mode, old=None):
        if mode not in {"full", "delta", "adaptive"}:
            raise ValueError("unknown roster mode")
        self.mode = mode
        self.old = old
        self.kind = None
        self.state = None

    def request_fields(self):
        # Stateless server lookup by the client's committed roster digest. Client/server
        # can each resolve that same previously published roster; no free negotiation.
        fields = {"roster_mode": self.mode}
        if self.mode != "full" and self.old is not None:
            fields["roster_base"] = self.old.digest
        return fields

    def send(self, query):
        old = self.old
        if old is None or self.mode == "full":
            self.kind = "full"
        elif old.digest == query.digest:
            self.kind = "ref"
        elif self.mode == "adaptive" and not prefer_delta(old, query):
            self.kind = "full"
        else:
            self.kind = "delta"
        if self.kind == "full":
            return b"F" + query.packet
        base = bytes.fromhex(old.digest)
        if self.kind == "ref":
            return b"R" + base
        removed_base = {addr(k) for k in old.keys}
        target = {addr(k) for k in query.keys}
        return b"P" + base + bench.pack(encode_patch(removed_base, target, "rank"))

    def receive(self, packet, target_digest):
        tag = packet[:1]
        if tag == b"F":
            state = RosterState(tuple(unpack_keys(packet[1:], 20)))
        elif tag in (b"R", b"P"):
            old = self.old
            if old is None or packet[1:33] != bytes.fromhex(old.digest):
                raise ValueError("missing or incorrect roster base")
            if tag == b"R":
                if len(packet) != 33:
                    raise ValueError("invalid roster reference")
                state = old
            else:
                base = {addr(k) for k in old.keys}
                target = apply_patch(base, gzip.decompress(packet[33:]))
                state = RosterState(tuple(sorted(key(k) for k in target)))
        else:
            raise ValueError("invalid roster message")
        if state.digest != target_digest:
            raise ValueError("wrong target roster")
        self.state = state
        return state.keys


def measure_roster(source, built, query, cached=False, old=None, mode="adaptive", return_rows=False):
    transfer = RosterTransfer(mode, old)
    measurement = bench.measure(source, built, query, cached, roster_transfer=transfer, return_rows=return_rows)
    measurement["roster_kind"] = transfer.kind
    return measurement, transfer.state
