"""Replay the Ethereum PoolTogether winner-compute task over committed published results."""
import csv
import gzip
import hashlib
import json
import random
import statistics
import struct
from collections import Counter, defaultdict
from pathlib import Path
from time import process_time_ns

from acrimp.core import MerkleTree, make_response
from queryscreen import adaptive_bench as b
from queryscreen.adaptive_roster import RosterTransfer
from queryscreen.adaptive_rule import METHODS
from queryscreen.bootstrap import addr, boundary_ids, hash_bytes, key, packed_keys, response, split_wire
from queryscreen.real_access_bench import observed_menu
from queryscreen.recovery_auth import encode, leaf

DATA = Path(__file__).resolve().parents[1] / 'data/raw/mixed-access/prize'
POOL = '0x7865d01da4c9ba2f69b7879e6d2483ab6b354d95'
POLICIES = (*METHODS, 'history', 'threshold', 'whole-vault')
ACTION = {m: bytes([i]) for i,m in enumerate((*METHODS, 'whole-vault'))}
EMPTY = hashlib.sha256(b'empty PoolTogether vault').hexdigest()


def source_from(v):
    # One prize record maps the winner address to all its tier/index lists.
    buckets = {key(r['user']): {r['user']: r['prizes']} for r in v['winners']}
    keys = sorted(buckets)
    tree = MerkleTree([leaf(addr(k), buckets[k]) for k in keys]) if keys else None
    root = tree.root.hex() if tree else EMPTY
    return b.Source(keys, buckets, tree, dict(root=root, base=tree.base if tree else 1, count=len(keys)), 0)


def anchors(draw, sources):
    manifest = {}
    methods = []
    for v,s in zip(draw['vaults'], sources):
        built = {m: b.build_method(s, m) for m in METHODS} if s.keys else {}
        methods.append(built)
        manifest[v['vault']] = dict(**s.context, digests={m: obj.digest for m,obj in built.items() if m != 'boundary'})
    # Same publisher and same universal anchor on all policies. Charge complete anchor delivery once/draw.
    raw = encode(dict(draw=draw['draw'], chain=1, pool=POOL, vaults=manifest))
    digest = hashlib.sha256(raw).digest()
    packed = b.pack(raw)
    decoded = gzip.decompress(packed)
    assert hashlib.sha256(decoded).digest() == digest
    return json.loads(decoded)['vaults'], methods, 32 + len(packed)


def exchange(source, verified, built, v, draw_id, m, prior):
    # The requester pins its own roster. Every strategy including whole-vault uses the same request.
    keys = sorted(key(k) for k in v['addresses'])
    digest = hash_bytes(b''.join(keys))
    roster = b.Query(keys, v['vault'], packed_keys(keys,20), digest, {}, 0)
    transfer = RosterTransfer('adaptive', prior)
    payload = transfer.send(roster)
    request = struct.pack('>I',draw_id) + key(v['vault']) + ACTION[m] + bytes.fromhex(digest) + payload
    # Fail closed on a wrong base/roster. The bytes after the fixed 57-byte header are the actual packet.
    assert struct.unpack('>I', request[:4])[0] == draw_id and addr(request[4:24])==v['vault'] and request[24:25]==ACTION[m]
    server_keys = transfer.receive(request[57:],request[25:57].hex())
    if m == 'whole-vault':
        data = {addr(k): source.buckets[k] for k in source.keys}
        wire = response([b'', b'', b'', b'', b.pack(encode(data))])
        _,_,_,_,packet = split_wire(wire)
        restored = json.loads(gzip.decompress(packet))
        records = [leaf(k,restored[k]) for k in sorted(restored)]
        assert len(records) == verified['count'] and MerkleTree(records).root.hex() == verified['root']
        members = set(keys)
        out = {a: rec[a] for a,rec in restored.items() if key(a) in members}
    else:
        method = built[m]
        width = b.WIDTHS[m]
        positions = b.candidates(method.directory, width, server_keys)
        ids = positions if width > 0 else boundary_ids(source.keys, positions)
        proof = b.pack(make_response(source.tree, ids, {}))
        hits = {addr(k):source.buckets[k] for k in server_keys if k in source.buckets}
        directory = b'D' + method.packet if width else b''
        # b.accept expects its five original fields. Only three need transmission;
        # both peers already possess anchor context, and requester knows its own roster.
        wire = response([b'', b'', directory, proof, b.pack(encode(hits))])
        _,_,directory,proof,data = split_wire(wire)
        ctx = dict(root=verified['root'], base=verified['base'], count=verified['count'],
                   method=m, dir_sha=verified['digests'].get(m,''), list_sha=digest)
        out,_ = b.accept(response([encode(ctx),roster.packet,directory,proof,data]),ctx)
    return len(request)+len(wire),len(payload),transfer.state,out


def replay(draw, policy):
    start = process_time_ns()
    sources = [source_from(v) for v in draw['vaults']]
    manifests, built, anchor_size = anchors(draw,sources)
    setup = process_time_ns()-start
    rows = []
    prior = None
    for i,(v,s,methods) in enumerate(zip(draw['vaults'], sources, built)):
        start = process_time_ns()
        manifest = manifests[v['vault']]
        n,q = manifest['count'], len(v['addresses'])
        if not q or not n:
            m = 'empty'
            out = {}
            size = roster_bytes = 0
        else:
            m = observed_menu(policy,n,q,prior=i>0)
            size,roster_bytes,prior,out = exchange(s,manifest,methods,v,draw['draw'],m,prior)
        cpu = process_time_ns()-start
        # Independent read of committed public task output; each address must match the full prize-index mapping.
        assert out == {r['user']:r['prizes'] for r in v['winners']}
        rows.append(dict(draw=draw['draw'],vault=v['vault'],order=i,q=q,n=n,policy=policy,method=m,
                         wire=size+(anchor_size if i==0 else 0), roster_bytes=roster_bytes, anchor=anchor_size if i==0 else 0,
                         online_ns=cpu, setup_ns=setup if i==0 else 0))
    return rows


def main():
    obj=json.loads((DATA/'trace.json').read_text())
    assert obj['pool'] == POOL and obj['chain'] == 1
    by_key=defaultdict(list)
    totals=defaultdict(list)
    for rep in range(7):
        policies=list(POLICIES)
        random.Random(1701+rep).shuffle(policies)
        for policy in policies:
            rows=[r for d in obj['draws'] for r in replay(d,policy)]
            for r in rows:
                by_key[r['draw'],r['order'],policy].append(r)
            totals[policy].append([sum(r[k] for r in rows) for k in ['wire','setup_ns','online_ns']])
    per=[]
    for rows in by_key.values():
        r=rows[0].copy()
        assert len({(x['wire'],x['method']) for x in rows})==1
        for k in ['online_ns','setup_ns']:
            r[k]=statistics.median(x[k] for x in rows)
        per.append(r)
    with (DATA/'per-call.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=per[0]); w.writeheader(); w.writerows(sorted(per,key=lambda r:(r['draw'],r['order'],r['policy'])))
    summary={}
    for p in POLICIES:
        runs=totals[p]
        summary[p]=dict(wire=runs[0][0], cpu_ms=statistics.median((s+o)/1e6 for _,s,o in runs),
                        online_ms=statistics.median(o/1e6 for _,s,o in runs),setup_ms=statistics.median(s/1e6 for _,s,o in runs),
                        actions=dict(Counter(r['method'] for r in per if r['policy']==p)))
    with (DATA/'cpu-repetitions.csv').open('w') as f:
        w=csv.writer(f)
        w.writerow(['policy','repeat','wire','setup_ns','online_ns'])
        for p in POLICIES:
            for rep,values in enumerate(totals[p]):
                w.writerow([p,rep,*values])
    (DATA/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary)


if __name__=='__main__':
    main()
