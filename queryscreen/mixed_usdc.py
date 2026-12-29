"""Ordered replay of the recipient check in Disperse USDC payments."""
import gzip
import json
import struct
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
from time import process_time_ns

from acrimp.core import MerkleTree, decode_response, make_response, verify_response
from queryscreen import adaptive_bench as codec
from queryscreen.adaptive_rule import METHODS, choose
from queryscreen.adaptive_threshold import choose_threshold
from queryscreen.bootstrap import ROOT, boundary_ids, check_gaps, packed_keys, unpack_keys

RAW = ROOT / 'data/raw/mixed-access'
OUT = ROOT / 'results/mixed-usdc'
POLICIES = (*METHODS, 'history', 'threshold')
U32 = struct.Struct('>I')


def load(name):
    return json.loads((RAW / name).read_text())


def digest(b):
    return sha256(b).digest()


def addr(value):
    return bytes.fromhex(value.removeprefix('0x'))


def encode_dir(method, keys):
    width = codec.WIDTHS[method]
    if width < 0:
        raw = codec.make_bloom(keys, -width)
        return raw, codec.pack(raw)
    values = tuple(k[:width] for k in keys)
    return values, packed_keys(values, width)


def flat(data):
    return data if isinstance(data, bytes) else b''.join(data)


class Snapshot:
    def __init__(self, members, archive):
        self.keys = tuple(sorted(members))
        self.tree = MerkleTree(self.keys)
        self.dirs = {m: encode_dir(m, self.keys) for m in METHODS if m != 'boundary'}
        self.manifest = U32.pack(len(self.keys)) + self.tree.root + b''.join(
            digest(flat(data)) for data, _ in self.dirs.values())
        self.anchor = digest(self.manifest)
        self.archive = archive
        for m, (data, _) in self.dirs.items():
            archive[m,digest(flat(data))] = data


def read_trace(month=None):
    suffix = '' if month is None else '-' + month
    before = set(map(addr, load(f'rpc/usdc{suffix}/initial.json')))
    updates = load(f'rpc/usdc{suffix}/updates.json')
    calls = load(f'batch{suffix}/queries-attempted.json')
    calls = [r for r in calls if r['keys']]
    old_order = [(r['block'], r['txIndex']) for r in calls]
    assert sorted(set(old_order)) == old_order
    assert [(r['block'], r['tx_index'], r['log_index']) for r in updates] == sorted(
        (r['block'], r['tx_index'], r['log_index']) for r in updates)
    versions = {}
    archive = {}
    positions = []
    j = 0
    setup = process_time_ns()
    for call, pos in zip(calls, old_order):
        while j < len(updates) and (updates[j]['block'], updates[j]['tx_index']) < pos:
            update = updates[j]
            k = addr(update['address'])
            assert (update['add'] != (k in before)) == update['changed']
            (before.add if update['add'] else before.discard)(k)
            j += 1
        if j < len(updates):
            assert (updates[j]['block'], updates[j]['tx_index']) != pos
        members = frozenset(before)
        if members not in versions:
            versions[members] = Snapshot(members, archive)
        keys = tuple(sorted(set(map(addr, call['keys']))))
        assert keys
        if month is None:
            assert not members.intersection(keys)  # includes one audited out-of-gas prefix
        positions.append((call, versions[members], keys))
    return positions, (process_time_ns()-setup)/1e6


def delta(old, new, w):
    if w < 0:
        return U32.pack(len(new)) + bytes(a ^ b for a, b in zip(old.ljust(len(new), b'\0'), new))
    a, b = Counter(old), Counter(new)
    minus, plus = sorted((a-b).elements()), sorted((b-a).elements())
    return U32.pack(len(minus)) + b''.join(minus + plus)


def patch(old, msg, w):
    n = U32.unpack_from(msg)[0]
    body = msg[4:]
    if w < 0:
        assert len(body) == n
        return bytes(a ^ b for a,b in zip(old.ljust(n, b'\0'), body))
    assert len(body) % w == 0 and n*w <= len(body)
    values = [body[i:i+w] for i in range(0,len(body),w)]
    counts = Counter(old)
    counts.subtract(values[:n])
    assert all(v >= 0 for v in counts.values())
    counts.update(values[n:])
    return tuple(sorted(counts.elements()))


@dataclass
class Client:
    manifest: bytes = b''
    slot: str | None = None
    directory: object = None
    directory_digest: bytes = b''
    directory_root: bytes = b''
    age: int = 0
    last_keys: tuple = ()
    last_matches: frozenset = field(default_factory=frozenset)


def run_one(s, keys, tx, c, policy):
    # The registry anchor and transaction are available to both peers. Count the
    # transmitted manifest even if the query will subsequently be answered locally.
    wire = 0
    fresh = c.manifest != s.manifest
    once = c.age == 1
    if fresh:
        manifest = bytes(s.manifest)
        assert digest(manifest) == s.anchor
        wire += 32 + len(manifest)    # request by registry commitment, reply
        c.manifest, c.age, c.last_keys = manifest, 0, ()
    c.age += 1
    if keys == c.last_keys:
        return wire, 'result-ref', c.last_matches, 0
    slot = c.slot if c.directory_root == s.anchor else None
    n = U32.unpack_from(c.manifest)[0]
    root = c.manifest[4:36]
    base = 1 << (n-1).bit_length()
    if callable(policy):
        m = policy(n,keys,c,slot)
        if m not in METHODS:
            raise ValueError('unknown candidate method')
    elif policy == 'history':
        menu = METHODS if fresh and once else tuple(dict.fromkeys(('boundary','p24',*([slot] if slot else []))))
        m = choose(n,len(keys),(slot,) if slot else (),menu)
    elif policy == 'threshold' or isinstance(policy, int):
        m = choose_threshold(n,len(keys),slot,512 if policy == 'threshold' else policy)
    else:
        m = policy
    w = codec.WIDTHS[m]
    dbytes = 0
    contact = False
    if w and slot != m:
        new, full = s.dirs[m]
        body, kind = full, b'F'
        if c.slot == m:
            wire += 32  # Advertise the old digest even if the full packet wins.
            old = s.archive[m,c.directory_digest]
            change = codec.pack(delta(old,new,w))
            if len(change) < len(full):
                kind, body = b'D', change
        packet = kind + body
        if packet[:1] == b'D':
            decoded = patch(c.directory,gzip.decompress(packet[1:]),w)
        else:
            decoded = gzip.decompress(packet[1:]) if w < 0 else tuple(unpack_keys(packet[1:],w))
        idx = METHODS.index(m) - 1
        if digest(flat(decoded)) != c.manifest[36+32*idx:68+32*idx]:
            raise ValueError('directory differs from commitment')
        c.slot,c.directory_root,c.directory = m,s.anchor,decoded
        c.directory_digest = c.manifest[36+32*idx:68+32*idx]
        dbytes = 4 + len(packet)
        wire += dbytes
        contact = True
    directory = c.directory if w else None
    if m == 'exact':
        # The full authenticated directory answers positives as well as negatives.
        matches = set(keys).intersection(directory)
    else:
        candidates = codec.candidates(directory,w,keys)
        matches = set()
        if candidates:
            targets = candidates if w > 0 else boundary_ids(s.keys,candidates)
            proof = codec.pack(make_response(s.tree,targets,{}))
            decoded = gzip.decompress(proof)
            opened = decode_response(decoded)[2]
            verify_response(decoded,base,root,0,candidates if w>0 else sorted(opened),{})
            if w <= 0:
                check_gaps(n,opened,candidates)
            matches.update(set(keys).intersection(opened.values()))
            wire += 4 + len(proof)
            contact = True
    if contact:
        wire += len(tx) + 32 + 1  # transaction ID, version commitment, requested method
    c.last_keys,c.last_matches = keys,frozenset(matches)
    return wire,m,c.last_matches,dbytes


def replay(trace, policy, scope):
    clients = defaultdict(Client)
    rows = []
    for i,(call,s,keys) in enumerate(trace):
        c = clients[call['caller'] if scope=='sender' else 'all']
        tx = addr(call['hash'])
        start = process_time_ns()
        b,m,matching,d = run_one(s,keys,tx,c,policy)
        cpu = process_time_ns()-start
        assert matching == set(keys).intersection(s.keys)
        rows.append((i,b,m,cpu,d))
    return rows
