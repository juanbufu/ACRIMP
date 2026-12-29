"""Compact binary Merkle multiproofs with previously authenticated cache anchors."""
import csv
from collections import ChainMap
from collections.abc import Mapping
from dataclasses import dataclass, field
import hashlib
import json
import struct
import sys
from types import MappingProxyType

_U32 = struct.Struct('>I')
_HEADER = struct.Struct('>4sQ32sII')
_MAGIC = b'PC01'


def _leaf(record):
    return hashlib.sha256(b'\x00' + record).digest()


def _branch(left, right):
    return hashlib.sha256(b'\x01' + left + right).digest()


def _base(base):
    if type(base) is not int or base < 1 or base & (base - 1) or base > 2**31:
        raise ValueError('base must be a representable power of two')


def _positions(base, positions):
    if any(type(p) is not int or not 1 < p < 2 * base for p in positions):
        raise ValueError('invalid cache position')


def _targets(base, targets):
    if any(type(i) is not int or not 0 <= i < base for i in targets):
        raise ValueError('invalid target index')
    if len(set(targets)) != len(targets):
        raise ValueError('duplicate target index')


def _closure(positions):
    known = set(positions)
    pending = list(known)
    while pending:
        pos = pending.pop()
        if pos > 1 and pos ^ 1 in known and pos // 2 not in known:
            known.add(pos // 2)
            pending.append(pos // 2)
    return known


def _plan(base, targets, cached):
    leaves = {base + i for i in targets}
    if leaves <= cached | {1}:
        return set(), set()
    trusted = _closure(cached) | {1}
    need, anchors = set(), set()
    for pos in leaves - trusted:
        while pos not in trusted:
            need.add(pos)
            pos //= 2
        need.add(pos)
        anchors.add(pos)
    sources = cached | leaves
    free = _closure(sources)
    fetched, visited = set(), set()

    def visit(pos, forced=False):
        if not forced and pos in cached:
            return
        if pos >= base:
            if pos not in sources:
                fetched.add(pos)
            return
        if not forced and pos not in free:
            fetched.add(pos)
            return
        if pos in visited:
            return
        visit(2 * pos, 2 * pos in need)
        visit(2 * pos + 1, 2 * pos + 1 in need)
        visited.add(pos)

    for pos in anchors:
        visit(pos, True)
    return fetched, anchors


def required_positions(base: int, targets: list[int], cached: set[int]) -> set[int]:
    """Return the minimal missing hash frontier; cached parents require paths."""
    _base(base)
    _targets(base, targets)
    _positions(base, cached)
    return _plan(base, targets, set(cached))[0]


class MerkleTree:
    def __init__(self, records: list[bytes]):
        if not records or any(not isinstance(r, bytes) for r in records):
            raise ValueError('records must be nonempty bytes records')
        self.records = list(records)
        self.base = 1 << (len(records) - 1).bit_length()
        _base(self.base)
        self.version = 0
        self._hashes = bytearray(2 * self.base * 32)
        padding = hashlib.sha256(b'\x02').digest()
        for i in range(self.base):
            self._put(self.base + i, _leaf(records[i]) if i < len(records) else padding)
        for pos in range(self.base - 1, 0, -1):
            self._put(pos, _branch(self.node(2 * pos), self.node(2 * pos + 1)))

    @property
    def root(self):
        return self.node(1)

    def _put(self, pos, digest):
        self._hashes[32 * pos:32 * (pos + 1)] = digest

    def node(self, pos) -> bytes:
        if type(pos) is not int or not 1 <= pos < 2 * self.base:
            raise ValueError('invalid node position')
        return bytes(self._hashes[32 * pos:32 * (pos + 1)])

    def update(self, changes: dict[int, bytes]) -> set[int]:
        if any(type(i) is not int or not 0 <= i < len(self.records) or
               not isinstance(record, bytes) for i, record in changes.items()):
            raise ValueError('invalid record update')
        changed, parents = set(), set()
        for i, record in changes.items():
            if record != self.records[i]:
                self.records[i] = record
                pos = self.base + i
                self._put(pos, _leaf(record))
                changed.add(pos)
                if pos > 1:
                    parents.add(pos // 2)
        while parents:
            next_level = set()
            for pos in parents:
                digest = _branch(self.node(2 * pos), self.node(2 * pos + 1))
                if digest != self.node(pos):
                    self._put(pos, digest)
                    changed.add(pos)
                    if pos > 1:
                        next_level.add(pos // 2)
            parents = next_level
        if changed:
            self.version += 1
        return changed


@dataclass(frozen=True)
class AuthenticatedCache(Mapping):
    """Externally read-only cache bound to an already certified context.

    Construction validates shape, not authenticity: the caller must first
    authenticate these entries against root/version, charging that admission.
    The initial copy isolates caller mutations. advance_verified is the only
    supported context change; this is a single-owner object, not a snapshot.
    """
    base: int
    root: bytes
    version: int
    _entries: Mapping = field(repr=False)
    _storage: dict = field(repr=False)
    backing_dict_bytes: int

    def __init__(self, base, root, version, entries):
        _base(base)
        if not isinstance(root, bytes) or len(root) != 32:
            raise ValueError('invalid certified root')
        if type(version) is not int or not 0 <= version < 2**64:
            raise ValueError('invalid certified version')
        copied = dict(entries)
        _positions(base, copied)
        if any(not isinstance(value, bytes) or len(value) != 32 for value in copied.values()):
            raise ValueError('invalid cached digest')
        object.__setattr__(self, 'base', base)
        object.__setattr__(self, 'root', root)
        object.__setattr__(self, 'version', version)
        object.__setattr__(self, '_entries', MappingProxyType(copied))
        object.__setattr__(self, '_storage', copied)
        object.__setattr__(self, 'backing_dict_bytes', sys.getsizeof(copied))

    def advance_verified(self, changed: dict[int, bytes], newroot: bytes, newversion: int) -> int:
        """Apply an independently verified complete root transition in O(delta).

        The trusted caller MUST authenticate the complete changed-node delta
        against the old root and derive newroot before calling; this method
        does not verify a wire witness. It updates resident positions only.
        No concurrent readers or retained old-version cache/result views are
        supported. Invalid arguments leave both entries and context intact.
        """
        if not isinstance(newroot, bytes) or len(newroot) != 32:
            raise ValueError('invalid new root')
        if type(newversion) is not int or not self.version < newversion < 2**64:
            raise ValueError('new version must advance monotonically')
        if not isinstance(changed, dict):
            raise ValueError('changed nodes must be a dictionary')
        if any(type(pos) is not int or not 1 <= pos < 2 * self.base or
               not isinstance(digest, bytes) or len(digest) != 32
               for pos, digest in changed.items()):
            raise ValueError('invalid changed node')
        if 1 in changed and changed[1] != newroot:
            raise ValueError('changed root disagrees with new root')
        writes = 0
        for pos, digest in changed.items():
            if pos in self._storage:
                self._storage[pos] = digest
                writes += 1
        object.__setattr__(self, 'root', newroot)
        object.__setattr__(self, 'version', newversion)
        return writes

    def __getitem__(self, pos):
        return self._entries[pos]

    def __iter__(self):
        return iter(self._entries)

    def __len__(self):
        return len(self._entries)

    def __contains__(self, pos):
        return pos in self._entries


def _context(cache, root, version):
    if isinstance(cache, AuthenticatedCache) and (cache.root != root or cache.version != version):
        raise ValueError('cache belongs to a different root or version')


def _direct_hits(base, targets, cache):
    return isinstance(cache, AuthenticatedCache) and all(base + i == 1 or base + i in cache for i in targets)


def _cache(base, cache):
    if isinstance(cache, AuthenticatedCache):
        if cache.base != base:
            raise ValueError('cache belongs to a different tree size')
        return
    _positions(base, cache)
    if any(not isinstance(value, bytes) or len(value) != 32 for value in cache.values()):
        raise ValueError('invalid cached digest')


def make_response(tree, targets, cache: dict[int, bytes]) -> bytes:
    _targets(tree.base, targets)
    if any(i >= len(tree.records) for i in targets):
        raise ValueError('target is padding')
    _cache(tree.base, cache)
    _context(cache, tree.root, tree.version)
    proof = [] if _direct_hits(tree.base, targets, cache) else sorted(required_positions(tree.base, targets, set(cache)))
    result = bytearray(_HEADER.pack(_MAGIC, tree.version, tree.root, len(targets), len(proof)))
    for i in targets:
        record = tree.records[i]
        result.extend(struct.pack('>II', i, len(record)))
        result.extend(record)
    for pos in proof:
        result.extend(_U32.pack(pos))
        result.extend(tree.node(pos))
    return bytes(result)


def decode_response(response: bytes):
    """Decode strictly; return (version, root, ordered records, positioned proof)."""
    if not isinstance(response, bytes) or len(response) < _HEADER.size:
        raise ValueError('truncated response')
    magic, version, root, count, proof_count = _HEADER.unpack_from(response)
    if magic != _MAGIC:
        raise ValueError('wrong response format')
    offset, records, proof = _HEADER.size, {}, {}
    if count * 8 + proof_count * 36 > len(response) - offset:
        raise ValueError('impossible response counts')
    for _ in range(count):
        if offset + 8 > len(response):
            raise ValueError('truncated record header')
        index, size = struct.unpack_from('>II', response, offset)
        offset += 8
        if index in records or size > len(response) - offset:
            raise ValueError('duplicate or truncated record')
        records[index] = response[offset:offset + size]
        offset += size
    for _ in range(proof_count):
        if offset + 36 > len(response):
            raise ValueError('truncated proof')
        pos = _U32.unpack_from(response, offset)[0]
        if pos in proof:
            raise ValueError('duplicate proof position')
        proof[pos] = response[offset + 4:offset + 36]
        offset += 36
    if offset != len(response):
        raise ValueError('extra response bytes')
    return version, root, records, proof


def verify_response(response: bytes, base: int, expected_root: bytes,
                    expected_version: int, targets: list[int], cache: Mapping[int, bytes]) -> Mapping[int, bytes]:
    """Authenticate every returned record without access to a server tree.

    Cache values must have been certified against expected_root by the caller.
    A cached parent does not certify a new child unless its path is recomputed.
    Certified AuthenticatedCache direct hits cost O(targets) and return a lazy
    available-node mapping; plain mappings retain full boundary validation.
    """
    _base(base)
    _targets(base, targets)
    _cache(base, cache)
    if not isinstance(expected_root, bytes) or len(expected_root) != 32:
        raise ValueError('invalid expected root')
    if type(expected_version) is not int or not 0 <= expected_version < 2**64:
        raise ValueError('invalid expected version')
    version, root, records, proof = decode_response(response)
    if root != expected_root or version != expected_version:
        raise ValueError('wrong root or stale version')
    if list(records) != targets:
        raise ValueError('wrong target sequence')
    _context(cache, expected_root, expected_version)
    if _direct_hits(base, targets, cache):
        if proof:
            raise ValueError('extra proof positions')
        for index, record in records.items():
            pos = base + index
            digest = expected_root if pos == 1 else cache[pos]
            if _leaf(record) != digest:
                raise ValueError('authentication hash mismatch')
        return ChainMap({1: expected_root}, cache)
    required, anchors = _plan(base, targets, set(cache))
    if set(proof) != required:
        raise ValueError('missing or extra proof positions')
    known = {1: expected_root, **cache}

    def add(pos, digest):
        if pos in known and known[pos] != digest:
            raise ValueError('authentication hash mismatch')
        known[pos] = digest

    if not anchors:
        for index, record in records.items():
            add(base + index, _leaf(record))
        return known

    # Derive trusted anchors from cache alone before mixing in untrusted data.
    for pos in sorted(_closure(set(cache)), reverse=True):
        if pos < base and 2 * pos in known and 2 * pos + 1 in known:
            add(pos, _branch(known[2 * pos], known[2 * pos + 1]))
    trusted = set(known)
    for pos, digest in proof.items():
        add(pos, digest)
    for index, record in records.items():
        add(base + index, _leaf(record))

    def compute(pos, force=False):
        if not force and pos in known:
            return known[pos]
        if pos >= base:
            raise ValueError('missing leaf hash')
        digest = _branch(compute(2 * pos), compute(2 * pos + 1))
        add(pos, digest)
        return digest

    # Recompute every branch on a target-to-anchor path even if cached.
    need = set()
    for index in targets:
        pos = base + index
        while pos not in trusted:
            need.add(pos)
            pos //= 2
        if base + index not in trusted:
            need.add(pos)

    def authenticate(pos):
        if pos not in need or pos >= base:
            return compute(pos)
        digest = _branch(authenticate(2 * pos), authenticate(2 * pos + 1))
        add(pos, digest)
        return digest

    for anchor in anchors:
        authenticate(anchor)
    return known


def full_cache(tree, kind='leaves') -> dict[int, bytes]:
    if kind not in ('leaves', 'tree'):
        raise ValueError('unknown full-cache kind')
    return {pos: tree.node(pos) for pos in range(max(2, tree.base) if kind == 'leaves' else 2,
                                               2 * tree.base)}


def load_records(path) -> list[bytes]:
    """Canonical JSON of all CSV string fields; reject ambiguous/duplicate rows."""
    records, seen = [], set()
    with open(path, encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle, strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError('missing or duplicate CSV field names')
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError('CSV row does not match header')
            record = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
            if record in seen:
                raise ValueError('duplicate CSV record')
            seen.add(record)
            records.append(record)
    if not records:
        raise ValueError('empty CSV dataset')
    return records
