"""Matched Kim-style mechanism port (not the authors' dissemination system).

Point witnesses, signed checkpoints, reliable sender shadow, result references and
batch encoding match adaptive_fused. Only the upper eight directory levels change.
Old anchors cannot terminate a proof under a different signed root. Old sibling
digests can still be *inputs* to an independently authenticated reconstruction.
"""

import sys
from hmac import compare_digest, digest

from screening.daily_binding import auth
from screening.daily_binding import replay as r

from . import adaptive_directory as directory
from . import policies, rival

ARMS = ("kim-ancestor", "kim-ancestor-side")


class Memo(r.NodeMemo):
    """Upper directory: one *received* witness per level, in both arms."""

    def __init__(self, arm):
        if arm not in ARMS:
            raise ValueError("unknown Kim arm")
        super().__init__(True)  # lower-level point witness codec, common to both
        self.deep = arm == ARMS[1]
        self.epoch = None
        # Fixed-size storage. Depths 1..8; no record for the root itself.
        self.pos = bytearray(18)
        self.values = bytearray(9 * 32)
        self.certified = bytearray(9)
        self.anchor_hits = self.side_descents = 0

    def cost(self):
        return super().cost() + sum(
            sys.getsizeof(x) for x in (self.pos, self.values, self.certified, bytes(32))
        )

    def lookup(self, n):
        d = n.bit_length() - 1
        if r.U16.unpack_from(self.pos, 2 * d)[0] != n:
            return None
        return bytes(self.values[32 * d : 32 * d + 32])

    def plan(self, known, root):
        same_root = self.epoch == root
        parents, anchors = set(), set()
        hits = 0
        for leaf in known:
            n = leaf
            while n > 1:
                d = n.bit_length() - 1
                if (
                    same_root
                    and self.certified[d]
                    and r.U16.unpack_from(self.pos, 2 * d)[0] == n
                ):
                    break
                n //= 2
                parents.add(n)
            anchors.add(n)
            hits += int(n != 1)
        covered = parents | known.keys()
        frontier = sorted(
            {q for p in parents for q in (2 * p, 2 * p + 1) if q not in covered}
        )
        return parents, anchors, frontier, hits

    def admit(self, pairs, root, hits, descents):
        if self.epoch != root:
            self.certified[:] = bytes(9)
            self.epoch = root
        # Canonical frontier order. If a multi-key query transmits several
        # witnesses at a given depth, the last received one wins.
        for n, value in pairs:
            d = n.bit_length() - 1
            r.U16.pack_into(self.pos, 2 * d, n)
            self.values[32 * d : 32 * d + 32] = value
            self.certified[d] = 1
        self.anchor_hits, self.side_descents = hits, descents

    def missing_child(self, n):
        """Only one slot per depth, so there is at most one cached child."""
        d = n.bit_length()
        pos = r.U16.unpack_from(self.pos, 2 * d)[0]
        if pos >> 1 == n:
            return pos ^ 1
        return None

    def make_wire(self, state, known):
        _, _, frontier, hits = self.plan(known, state.root)
        pairs = []
        steps = []
        for target in frontier:
            n = target
            if self.deep:
                while n < 256:
                    child = self.missing_child(n)
                    if child is None or self.lookup(child ^ 1) != directory.current(
                        state, child ^ 1
                    ):
                        break
                    n = child
            steps.append(n.bit_length() - target.bit_length())
            pairs.append((n, directory.current(state, n)))
        count = sum(x > 0 for x in steps)
        # A single mode byte, then 32 bytes per obligation in canonical order.
        # If any depth changes, add a bitmap plus one depth byte per change.
        # At each step the UNIQUE local slot determines which child is missing.
        if count:
            flags = bytearray((len(steps) + 7) // 8)
            depths = bytearray()
            for i, step in enumerate(steps):
                if step:
                    flags[i // 8] |= 1 << (i % 8)
                    depths.append(step)
            header = b"S" + flags + depths
        else:
            header = b"D"
        self.admit(pairs, state.root, hits, count)
        return header + b"".join(h for _, h in pairs)

    def check_wire(self, wire, known, root):
        parents, anchors, frontier, hits = self.plan(known, root)
        rd = r.Reader(wire)
        tag = rd.take(1)
        steps = [0] * len(frontier)
        if tag == b"S" and self.deep:
            bits = rd.take((len(frontier) + 7) // 8)
            if len(frontier) % 8 and bits[-1] >> (len(frontier) % 8):
                raise ValueError("invalid branch bitmap")
            if not any(bits):
                raise ValueError("empty branch bitmap")
            for i, n in enumerate(frontier):
                if bits[i // 8] & (1 << (i % 8)):
                    step = rd.take(1)[0]
                    if not 1 <= step <= 9 - n.bit_length():
                        raise ValueError("invalid branch depth")
                    steps[i] = step
        elif tag != b"D":
            raise ValueError("unexpected directory tag")
        pairs = []
        computed = dict(known)
        for target, steps_here in zip(frontier, steps):
            n = target
            for _ in range(steps_here):
                child = self.missing_child(n)
                if child is None:
                    raise ValueError("missing retained witness")
                n = child
            value = rd.take(32)
            pairs.append((n, value))
            while n != target:
                other = self.lookup(n ^ 1)
                value = auth._node(other, value) if n % 2 else auth._node(value, other)
                n //= 2
            computed[target] = value
        rd.done()
        for p in sorted(parents, reverse=True):
            computed[p] = auth._node(computed[2 * p], computed[2 * p + 1])
        for a in anchors:
            expected = root if a == 1 else self.lookup(a)
            if computed[a] != expected:
                raise ValueError("unbound witness or stale directory anchor")
        # Neither a computed parent nor a locally reused digest may take a slot.
        self.admit(pairs, root, hits, sum(x > 0 for x in steps))


def setup(arm):
    client = policies.make_client("points", 65535)
    old = client.memo.cost()
    client.memo = Memo(arm)
    client.size += client.memo.cost() - old
    client.peak = client.size
    return client, Memo(arm)


def consume(reader, client, groups, cells, signed_root):
    # Defer answer admission until the directory authenticates the recovered shard roots.
    ordered = [k for keys in groups.values() for k in keys]
    flags = reader.take((len(ordered) + 7) // 8)
    if len(ordered) % 8 and flags[-1] >> (len(ordered) % 8):
        raise ValueError("invalid witness bitmap")
    missing = {k for i, k in enumerate(ordered) if flags[i // 8] & (1 << (i % 8))}
    known, values = {}, {}
    for s, keys in groups.items():
        open_keys = [k for k in keys if k in missing]
        if open_keys:
            raw = r.NodeMemo.decode(client.memo, reader.frame())
            known[s], found = auth.recover_points(s, open_keys, raw)
            values.update(found)
        else:
            cached = cells[keys[0]]
            if cached is None:
                raise ValueError("missing cached answer")
            known[s] = bytes(cached[0])
        for k in keys:
            if k not in missing:
                if cells[k] is None or cells[k][0] != known[s]:
                    raise ValueError("wrong cached shard")
                values[k] = cells[k][2]
    client.memo.check_wire(
        reader.frame(), {s + 256: h for s, h in known.items()}, signed_root
    )
    return known, values


def exchange(arm, session, who, row, state):
    client, sender = session
    start = r.NOW()
    token = row.version()
    groups = r.group(row.q)
    cells = {k: client.cell(k) for k in row.q}
    ready = all(c is not None and c[1] == client.last_root for c in cells.values())
    mode, block = rival.encode_refs(row.q, cells, client)
    request = (
        token
        + bytes([ready | mode])
        + r.U16.pack(len(row.q))
        + block
        + b"P" * len(groups)
    )
    received = r.NOW()
    rd = r.Reader(request)
    target = rd.take(r.POS.size)
    flags = rd.take(1)[0]
    count = r.U16.unpack(rd.take(2))[0]
    if flags & ~3:
        raise ValueError("invalid query flags")
    if not hasattr(sender, "answer_mirror"):
        sender.answer_mirror = rival.Mirror()
    mirror = sender.answer_mirror
    keys = (
        rival.decode_refs(rd, count, mirror)
        if flags & 2
        else [rd.take(auth.KEY_BYTES) for _ in range(count)]
    )
    requested = r.group(keys)
    if rd.take(len(requested)) != b"P" * len(requested):
        raise ValueError("invalid point modes")
    rd.done()
    root = state.root
    skip = bool(flags & 1) and getattr(sender, "last_root", None) == root
    signed = target + root
    chunks = [signed, digest(r.KEY, r.DOMAIN + signed, "sha256"), bytes([skip])]
    if not skip:
        missing_bits = bytearray((count + 7) // 8)
        pos = 0
        known = {}
        points = []
        for s, local in requested.items():
            leaf = state.shard_root(s)
            missing = []
            for k in local:
                if not mirror.has(k, leaf):
                    missing.append(k)
                    missing_bits[pos // 8] |= 1 << (pos % 8)
                pos += 1
            if missing:
                points.append(
                    r.framed(sender.encode(state.point_proof(s, missing), point=True))
                )
            known[256 + s] = leaf
        chunks.extend([missing_bits, *points, r.framed(sender.make_wire(state, known))])
    for k in keys:
        mirror.remember(k, state.shard_root(k[0]))
    sender.last_root = root
    packet = b"".join(chunks)
    sent = r.NOW()
    rd = r.Reader(packet)
    msg = rd.take(r.POS.size + 32)
    if msg[: r.POS.size] != token or not compare_digest(
        rd.take(32), digest(r.KEY, r.DOMAIN + msg, "sha256")
    ):
        raise ValueError("bad checkpoint")
    current = msg[r.POS.size :]
    marker = rd.take(1)
    if marker == b"\1":
        if not ready or current != client.last_root:
            raise ValueError("stale target")
        roots = {s: bytes(cells[local[0]][0]) for s, local in groups.items()}
        values = {k: c[2] for k, c in cells.items()}
    elif marker == b"\0":
        roots, values = consume(rd, client, groups, cells, current)
    else:
        raise ValueError("invalid result flag")
    rd.done()
    for k in row.q:
        client.remember(k, values[k], roots[k[0]], current)
    client.last_root = current
    end = r.NOW()
    if tuple(values[k] for k in row.q) != row.truth:
        raise ValueError("wrong FID")
    return {
        "anchor_hits": 0 if skip else client.memo.anchor_hits,
        "side_descents": 0 if skip else client.memo.side_descents,
        "request_B": len(request),
        "reply_B": len(packet),
        "server_ns": sent - received,
        "client_ns": received - start + end - sent,
    }, client.peak
