"""Two interchangeable local proof bodies over one validated client cache."""
from copy import copy
import hmac

from screening.daily_binding import auth, replay as r
from screening.binding_workloads import adaptive_fused, compact_audit as compact, rival


def shadow(sender):
    # Publisher-only speculative state. The answer mirror is read-only during both trials.
    result = copy(sender)
    result.slots = sender.slots.copy()
    result.valid = sender.valid.copy()
    result.tree = sender.tree.copy()
    return result


def payload(method, sender, groups, state, missing):
    chunks = [compact.bits([k in missing for keys in groups.values() for k in keys])]
    for scope, keys in groups.items():
        opened = [key for key in keys if key in missing]
        if opened and method == "A":
            chunks.append(compact.point_packet(state, scope, opened, sender))
        elif opened:
            encoded = sender.encode(state.point_proof(scope, opened), point=True)
            chunks.append(r.framed(encoded))
        if method == "B":
            sender.tree[256 + scope] = state.shard_root(scope)
    if method == "A":
        chunks.append(compact.pack_top(state, groups, sender))
    else:
        sender.scopes = sender.free_prefixes = tuple(groups)
        chunks.append(r.framed(sender.encode(b"")))
    return b"".join(chunks)


def receive_a(rd, client, groups, cells, root):
    ordered = [k for keys in groups.values() for k in keys]
    missing = {k for k, flag in zip(ordered, compact.flags(rd, len(ordered))) if flag}
    roots, values = {}, {}
    for scope, keys in groups.items():
        opened = [k for k in keys if k in missing]
        if opened:
            roots[scope], found = compact.read_points(rd, scope, opened, client.memo)
            values.update(found)
        elif cells[keys[0]] is not None:
            roots[scope] = bytes(cells[keys[0]][0])
        else:
            raise ValueError("missing cached scope")
        for key in keys:
            if key not in missing:
                if cells[key] is None or cells[key][0] != roots[scope]:
                    raise ValueError("stale cached answer")
                values[key] = cells[key][2]
    compact.check_top(rd, roots, root, client.memo)
    return roots, values


def exchange(policy, row, client, sender, state, history):
    """Framed as one request and one reply. Only the selected proof crosses the wire."""
    start = r.NOW()
    cells = {k: client.cell(k) for k in row.q}
    ready = all(c is not None and c[1] == client.last_root for c in cells.values())
    ref, key_block = rival.encode_refs(row.q, cells, client)
    request = row.version() + bytes([ready | ref]) + r.U16.pack(len(row.q)) + key_block
    serving = r.NOW()
    if not hasattr(sender, "answer_mirror"):
        sender.answer_mirror = rival.Mirror()
    mirror = sender.answer_mirror
    rd = r.Reader(request)
    pos = rd.take(r.POS.size)
    flags = rd.take(1)[0]
    count = r.U16.unpack(rd.take(2))[0]
    if flags & ~3 or not count:
        raise ValueError("invalid local request")
    keys = rival.decode_refs(rd, count, mirror) if flags & 2 else [rd.take(auth.KEY_BYTES) for _ in range(count)]
    rd.done()
    groups = r.group(keys)
    root = state.root
    skip = bool(flags & 1) and getattr(sender, "last_root", None) == root
    selected = "A" if policy == "auto" else policy
    trial_saving = 0
    body = b""
    if not skip:
        missing = {k for k in keys if not mirror.has(k, state.shard_root(k[0]))}
        if policy == "auto":
            # Trial A on a fork; trial B in-place. Install the A fork only if it wins.
            candidate = shadow(sender)
            compact_body = payload("A", candidate, groups, state, missing)
            repair_body = payload("B", sender, groups, state, missing)
            if len(compact_body) <= len(repair_body):
                vars(sender).update(vars(candidate))
                body = compact_body
            else:
                selected, body = "B", repair_body
            trial_saving = abs(len(compact_body) - len(repair_body))
        else:
            body = payload(selected, sender, groups, state, missing)
    for key in keys:
        mirror.remember(key, state.shard_root(key[0]))
    sender.last_root = root
    signed = pos + root
    tag = selected.encode("ascii") if policy == "auto" else b""
    packet = signed + hmac.digest(r.KEY, r.DOMAIN + signed, "sha256") + bytes([skip]) + tag + body
    verifying = r.NOW()
    rd = r.Reader(packet)
    head = rd.take(r.POS.size + 32)
    if head[:r.POS.size] != row.version() or not hmac.compare_digest(rd.take(32), hmac.digest(r.KEY, r.DOMAIN + head, "sha256")):
        raise ValueError("bad checkpoint")
    accepted_root = head[r.POS.size:]
    marker = rd.take(1)
    method = rd.take(1) if policy == "auto" else policy.encode("ascii")
    if method not in (b"A", b"B"):
        raise ValueError("invalid local method")
    if marker == b"\x01":
        if not ready or client.last_root != accepted_root:
            raise ValueError("stale target")
        roots = {k[0]: bytes(c[0]) for k, c in cells.items()}
        values = {k: c[2] for k, c in cells.items()}
    elif marker == b"\x00":
        consume = receive_a if method == b"A" else adaptive_fused.consume
        roots, values = consume(rd, client, r.group(row.q), cells, accepted_root)
    else:
        raise ValueError("invalid local result flag")
    rd.done()
    for k in row.q:
        client.remember(k, values[k], roots[k[0]], accepted_root)
    client.last_root = accepted_root
    if tuple(values[k] for k in row.q) != row.truth:
        raise ValueError("wrong authenticated value")
    return dict(request_B=len(request), reply_B=len(packet), server_ns=verifying-serving,
                client_ns=serving-start+r.NOW()-verifying, a_n=int(method == b"A"),
                b_n=int(method == b"B"), local_skip_n=int(skip), trial_gain_B=trial_saving)
