"""Wire-level exact joins for switching between authenticated directory encodings."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
import gzip
import hashlib
import json
from time import process_time

from acrimp.core import MerkleTree, decode_response, make_response, verify_response
from queryscreen.bootstrap import (
    addr, boundary_ids, check_gaps, hash_bytes, key, packed_keys, response,
    split_wire, unpack_keys,
)
from queryscreen.recovery_auth import encode, leaf

WIDTHS = {"boundary": 0, "p16": 2, "p24": 3, "p32": 4, "exact": 20,
          "bloom8": -8, "bloom12": -12, "bloom16": -16}
BLOOM_HASHES = {8: 6, 12: 8, 16: 11}


def elapsed_ms(start):
    return (process_time() - start) * 1000


def pack(blob):
    return gzip.compress(blob, compresslevel=6, mtime=0)


def row_id(row):
    return f"{row['chain_id']}:{row['transaction_hash']}:{row['log_index']}"


@dataclass
class Source:
    keys: list
    buckets: dict
    tree: MerkleTree
    context: dict
    setup_ms: float


def build_source(rows):
    start = process_time()
    buckets = defaultdict(dict)
    seen, chains, tokens = set(), set(), set()
    lower, upper = None, None
    for row in rows:
        ident, block = row_id(row), row["block_number"]
        if ident in seen:
            raise ValueError("duplicate event")
        seen.add(ident)
        recipient = key(row["to"])
        if len(recipient) != 20:
            raise ValueError("invalid recipient address")
        buckets[recipient][ident] = row
        chains.add(row["chain_id"])
        tokens.add(row["token_address"])
        lower = block if lower is None else min(lower, block)
        upper = block if upper is None else max(upper, block)
    if len(chains) != 1:
        raise ValueError("one nonempty event chain is required")
    keys = sorted(buckets)
    tree = MerkleTree([leaf(addr(k), buckets[k]) for k in keys])
    context = dict(root=tree.root.hex(), base=tree.base, count=len(keys), chain=chains.pop(),
                   bounds=[lower, upper], tokens=sorted(tokens))
    return Source(keys, buckets, tree, context, elapsed_ms(start))


def bloom_positions(k, size, hashes):
    digest = hashlib.sha256(k).digest()
    current = int.from_bytes(digest[:8], "big") % size
    step = int.from_bytes(digest[8:16], "big") | 1
    for _ in range(hashes):
        yield current
        current = (current + step) % size


def make_bloom(keys, bits):
    data = bytearray((len(keys) * bits + 7) // 8)
    for k in keys:
        for bit in bloom_positions(k, 8 * len(data), BLOOM_HASHES[bits]):
            data[bit // 8] |= 1 << (bit % 8)
    return bytes(data)


def candidates(directory, width, keys):
    if width < 0:
        hashes = BLOOM_HASHES[-width]
        size = 8 * len(directory)
        return [k for k in keys if all(directory[b // 8] & (1 << (b % 8))
                                        for b in bloom_positions(k, size, hashes))]
    if width == 0:
        return keys
    wanted = {k[:width] for k in keys}
    # Both peers use the ordered directory directly for small lists.
    if len(wanted) * len(directory).bit_length() < len(directory):
        positions = []
        for prefix in sorted(wanted):
            positions.extend(range(bisect_left(directory, prefix), bisect_right(directory, prefix)))
        return positions
    return [i for i, prefix in enumerate(directory) if prefix in wanted]


@dataclass(frozen=True)
class Retained:
    source_root: str
    method: str
    digest: str
    directory: object


@dataclass
class Method:
    name: str
    packet: bytes
    digest: str
    directory: object
    root: str
    setup_ms: float
    retained: Retained | None = None


def build_method(source, method):
    start = process_time()
    width = WIDTHS[method]
    if width < 0:
        directory = make_bloom(source.keys, -width)
        packet = pack(directory)
    elif width > 0:
        directory = [k[:width] for k in source.keys]
        packet = packed_keys(directory, width)
    else:
        directory, packet = None, b""
    digest = hash_bytes(packet) if width else ""
    return Method(method, packet, digest, directory, source.context["root"], elapsed_ms(start))


@dataclass
class Query:
    keys: list
    label: str
    packet: bytes
    digest: str
    gold: dict
    setup_ms: float


def prepare_query(rows, roster, label):
    start = process_time()
    keys = sorted({k if isinstance(k, bytes) else key(k) for k in roster})
    if any(len(k) != 20 for k in keys):
        raise ValueError("invalid roster address")
    packet, digest = packed_keys(keys, 20), hash_bytes(b"".join(keys))
    setup = elapsed_ms(start)
    members = {addr(k) for k in keys}
    # Deliberately independent of the server index. Test-oracle work is untimed.
    gold = {row_id(row): row for row in rows if row["to"].lower() in members}
    return Query(keys, str(label), packet, digest, gold, setup)


def read_directory(field, trusted, retained):
    method = trusted["method"]
    width, digest, root = WIDTHS[method], trusted["dir_sha"], trusted["root"]
    if not width:
        if field or digest:
            raise ValueError("unexpected directory")
        return None
    if field[:1] == b"R":
        if (retained is None or field[1:] != bytes.fromhex(digest)
                or (retained.source_root, retained.method, retained.digest) != (root, method, digest)):
            raise ValueError("unknown directory reference")
        return retained
    if field[:1] != b"D" or hash_bytes(field[1:]) != digest:
        raise ValueError("wrong directory commitment")
    directory = (gzip.decompress(field[1:]) if width < 0
                 else tuple(unpack_keys(field[1:], width)))
    n = trusted["count"]
    expected = (n * -width + 7) // 8 if width < 0 else n
    if len(directory) != expected:
        raise ValueError("wrong directory length")
    return Retained(root, method, digest, directory)


def accept(wire, trusted, retained=None, roster_transfer=None):
    meta, roster_packet, dir_field, proof_packet, bucket_packet = split_wire(wire)
    if json.loads(meta) != trusted:
        raise ValueError("wrong source/list context")
    if roster_transfer is None:
        keys = unpack_keys(roster_packet, 20)
        members = set(keys)
        if keys != sorted(members) or hash_bytes(b"".join(keys)) != trusted["list_sha"]:
            raise ValueError("wrong roster")
    else:
        keys = roster_transfer.receive(roster_packet, trusted["list_sha"])
        members = set(keys)
    cache = read_directory(dir_field, trusted, retained)
    width = WIDTHS[trusted["method"]]
    relevant = candidates(cache.directory if cache else None, width, keys)
    proof = gzip.decompress(proof_packet)
    opened = decode_response(proof)[2]
    targets = relevant if width > 0 else sorted(opened)
    verify_response(proof, trusted["base"], bytes.fromhex(trusted["root"]), 0, targets, {})
    if any(len(value) != 52 for value in opened.values()):
        raise ValueError("invalid address bucket leaf")
    if width <= 0:
        check_gaps(trusted["count"], opened, relevant)
    matches = {addr(value[:20]): value for value in opened.values() if value[:20] in members}
    buckets = json.loads(gzip.decompress(bucket_packet))
    if set(buckets) != set(matches):
        raise ValueError("missing or unexpected result buckets")
    result = {}
    for a, bucket in buckets.items():
        if leaf(a, bucket) != matches[a]:
            raise ValueError("wrong event bucket")
        result.update(bucket)
    return result, cache


def measure(source, built, query, cached=False, *, roster_transfer=None, return_rows=False):
    start = process_time()
    if source.context["root"] != built.root:
        raise ValueError("directory built for another source")
    width = WIDTHS[built.name]
    relevant = candidates(built.directory, width, query.keys)
    ids = relevant if width > 0 else boundary_ids(source.keys, relevant)
    hits = [k for k in query.keys if k in source.buckets]
    trusted = dict(source.context, method=built.name, dir_sha=built.digest, list_sha=query.digest,
                   list_version=query.label, query="all complete events where recipient in committed list")
    request_fields = dict(root=built.root, roster=query.label, method=built.name,
                          cached=bool(cached and width))
    roster_packet = query.packet
    if roster_transfer is not None:
        request_fields.update(roster_transfer.request_fields())
        roster_packet = roster_transfer.send(query)
    request = encode(request_fields)
    if width:
        directory = b"R" + bytes.fromhex(built.digest) if cached else b"D" + built.packet
    else:
        directory = b""
    proof = pack(make_response(source.tree, ids, {}))
    data = pack(encode({addr(k): source.buckets[k] for k in hits}))
    meta = encode(trusted)
    wire = response([meta, roster_packet, directory, proof, data])
    server = elapsed_ms(start)
    start = process_time()
    rows, retained = accept(wire, trusted, built.retained if cached else None, roster_transfer)
    client = elapsed_ms(start)
    if rows != query.gold:
        raise AssertionError("independent full scan disagrees")
    built.retained = retained
    measurement = dict(total_bytes=len(wire) + len(request), request_bytes=len(request), anchor_bytes=len(meta),
                framing_bytes=20, directory_bytes=len(directory), proof_bytes=len(proof),
                bucket_bytes=len(data), roster_bytes=len(roster_packet), server_ms=server, client_ms=client,
                opened=len(ids), hits=len(hits), result_rows=len(rows), cached=bool(cached and width))
    if return_rows:
        measurement["accepted_rows"] = rows
    return measurement
