"""Exploratory authenticated batch repair; not MPV/FVDQ reproduction.

Real Hop values; synthetic batch commitment and payload corruption. Recovery
assumes an available honest replica. Every diagnostic/replacement reply is
checked against the same root; persistent malicious denial is not solved.
"""
import csv
import hashlib
import json
import random
import struct
import time
from pathlib import Path

from acrimp.core import MerkleTree, _branch
try:
    import zstandard
except ImportError:
    zstandard = None

U = struct.Struct('>I')

def records_wire(records):
    return U.pack(len(records)) + b''.join(U.pack(len(r)) + r for r in records)


def records_read(data):
    if len(data) < 4:
        raise ValueError('truncated records')
    count = U.unpack_from(data)[0]
    result, offset = [], 4
    for _ in range(count):
        if offset + 4 > len(data):
            raise ValueError('truncated length')
        length = U.unpack_from(data, offset)[0]
        offset += 4
        if offset + length > len(data):
            raise ValueError('truncated value')
        result.append(data[offset:offset+length]); offset += length
    if offset != len(data):
        raise ValueError('trailing bytes')
    return result


def span(pos, n):
    level = pos.bit_length() - 1
    width = n >> level
    return (pos - (1 << level)) * width, width


def verify_children(parent, left, right):
    if len(left) != 32 or len(right) != 32 or _branch(left, right) != parent:
        raise ValueError('unauthenticated children')


def verify_cut(root, digests):
    if not digests or len(digests) & (len(digests)-1):
        raise ValueError('invalid cut')
    while len(digests) > 1:
        digests = [_branch(digests[i], digests[i+1]) for i in range(0,len(digests),2)]
    if digests[0] != root:
        raise ValueError('unauthenticated cut')


class Wire:
    def __init__(self, root, n, codec):
        # Protocol ID, schema/version marker, root, record count. Identical to
        # all policies; the trusted root itself is provisioned out of band.
        self.context = b'RP01' + U.pack(0) + root + U.pack(n)
        self.codec = codec
        self.bytes = 0
        self.rounds = 0
        self.encoding_s = 0.0
        self.frames = 0
        self.compressor = zstandard.ZstdCompressor(level=3) if codec == 'zstd' else None
        self.decompressor = zstandard.ZstdDecompressor() if codec == 'zstd' else None

    def transfer(self, body):
        start = time.perf_counter()
        raw = self.context + body
        wire = self.compressor.compress(raw) if self.compressor else raw
        # Actual length prefix accounted; transport RTT/TCP/TLS not measured.
        framed = U.pack(len(wire)) + wire
        declared = U.unpack_from(framed)[0]
        if declared != len(framed)-4:
            raise ValueError('framing')
        decoded = self.decompressor.decompress(framed[4:]) if self.decompressor else framed[4:]
        if not decoded.startswith(self.context):
            raise ValueError('context mismatch')
        self.bytes += len(framed); self.frames += 1
        self.encoding_s += time.perf_counter() - start
        return decoded[len(self.context):]


def run_case(records, corrupted, method, codec='raw', fault_in_diagnostics=False):
    n = len(records)
    if n < 1 or n & (n-1) or len(corrupted) != n:
        raise ValueError('requires power-of-two complete batch')
    construction_start = time.perf_counter()
    server = MerkleTree(records)
    construction_s = time.perf_counter() - construction_start
    wire = Wire(server.root, n, codec)
    start = time.perf_counter()
    # Initial data and optional cut are one compressed response, avoiding an
    # artificial framing/compression disadvantage for fixed chunks.
    kind, arg = (method.split(':') + ['0'])[:2]
    threshold = int(arg)
    cut = []
    cut_base = 1
    if kind == 'fixed':
        width = min(threshold,n)
        cut_base = n//width
        if cut_base > 1:
            cut = [server.node(cut_base+i) for i in range(cut_base)]
    wire.transfer(b'Q' + U.pack(n) + U.pack(cut_base)); wire.rounds += 1
    encoded_records = records_wire(corrupted)
    initial = wire.transfer(U.pack(len(encoded_records)) + encoded_records + U.pack(len(cut)) + b''.join(cut))
    record_length = U.unpack_from(initial)[0]
    observed_records = records_read(initial[4:4+record_length])
    offset = 4+record_length
    count = U.unpack_from(initial,offset)[0]; offset += 4
    if count != len(cut) or len(initial) != offset+32*count:
        raise ValueError('wrong cut length')
    if len(observed_records) != n:
        raise ValueError('wrong batch length')
    observed = MerkleTree(observed_records)
    trusted = {1: server.root}
    if count:
        cut = [initial[offset+32*i:offset+32*(i+1)] for i in range(count)]
        verify_cut(server.root,cut)
        trusted = {cut_base+i:digest for i,digest in enumerate(cut)}
    initial_bytes = wire.bytes
    if kind == 'lazyfixed' and observed.root != server.root:
        width = min(threshold,n)
        count = n//width
        if count > 1:
            wire.transfer(b'C'+U.pack(count)); wire.rounds += 1
            payload = wire.transfer(U.pack(count)+b''.join(server.node(count+i) for i in range(count)))
            if U.unpack_from(payload)[0] != count or len(payload) != 4+32*count:
                raise ValueError('bad lazy cut')
            cut=[payload[4+32*i:4+32*(i+1)] for i in range(count)]
            verify_cut(server.root,cut)
            trusted={count+i:digest for i,digest in enumerate(cut)}
    pending = [p for p,h in trusted.items() if observed.node(p) != h]
    diagnosed = 0; replaced = 0
    while pending:
        repair, split = [], []
        for pos in pending:
            left, width = span(pos, n)
            if kind in {'full', 'fixed', 'lazyfixed'}:
                stop = True
            elif kind == 'bisect' or kind.startswith('jump'):
                stop = width <= threshold
            elif kind == 'cost':
                # A declared heuristic, no knowledge of injected bad indices:
                # optimistic half-subtree repair vs children + one RTT valued
                # in byte equivalents. Negative cases must also be retained.
                replacement = len(records_wire(observed_records[left:left+width]))
                stop = width == 1 or replacement/2 <= 72 + threshold
            else:
                raise ValueError('unknown policy')
            (repair if stop else split).append(pos)
        requests = [(b'R',p) for p in repair] + [(b'D',p) for p in split]
        request = wire.transfer(U.pack(len(requests)) + b''.join(k+U.pack(p) for k,p in requests))
        parsed = [(request[4+5*i:5+5*i], U.unpack_from(request,5+5*i)[0]) for i in range(len(requests))]
        if parsed != requests:
            raise ValueError('request mismatch')
        response = bytearray(U.pack(len(requests)))
        for kind_op,pos in requests:
            if kind_op == b'R':
                left,width = span(pos,n)
                payload = records_wire(records[left:left+width])
            else:
                _,width = span(pos,n)
                fanout = min(int(kind[4:]),width) if kind.startswith('jump') else 2
                payload = U.pack(fanout) + b''.join(server.node(pos*fanout+j) for j in range(fanout))
                if fault_in_diagnostics:
                    payload = payload[:4]+bytes([payload[4]^1])+payload[5:]
            response.extend(kind_op + U.pack(pos) + U.pack(len(payload)) + payload)
        reply = wire.transfer(bytes(response)); wire.rounds += 1
        offset = 4; next_pending = []
        if U.unpack_from(reply)[0] != len(requests):
            raise ValueError('reply count')
        for expected_op,expected_pos in requests:
            op = reply[offset:offset+1]; pos,length = struct.unpack_from('>II',reply,offset+1); offset += 9
            payload = reply[offset:offset+length]; offset += length
            if (op,pos) != (expected_op,expected_pos):
                raise ValueError('unexpected reply')
            if op == b'R':
                left,width = span(pos,n)
                fresh = records_read(payload)
                if len(fresh) != width or MerkleTree(fresh).root != trusted[pos]:
                    raise ValueError('unauthenticated replacement')
                observed_records[left:left+width] = fresh; replaced += width
            else:
                fanout = U.unpack_from(payload)[0]
                _,width = span(pos,n)
                expected = min(int(kind[4:]),width) if kind.startswith('jump') else 2
                if fanout != expected or len(payload) != 4+fanout*32:
                    raise ValueError('wrong children length')
                child_hashes = [payload[4+32*j:4+32*(j+1)] for j in range(fanout)]
                try:
                    verify_cut(trusted[pos],child_hashes)
                except ValueError as e:
                    raise ValueError('unauthenticated children') from e
                diagnosed += 1
                for j,digest in enumerate(child_hashes):
                    child = pos*fanout+j
                    trusted[child] = digest
                    if observed.node(child) != digest:
                        next_pending.append(child)
        if offset != len(reply):
            raise ValueError('trailing reply')
        pending = next_pending
    # Independent final acceptance, not hidden access to injected fault indices.
    if MerkleTree(observed_records).root != server.root:
        raise ValueError('final root mismatch')
    cpu = time.perf_counter() - start
    return {'method':method,'codec':codec,'n':n,'total_bytes':wire.bytes,
            'initial_bytes':initial_bytes,
            'repair_bytes':wire.bytes-initial_bytes,'rounds':wire.rounds,
            'frames':wire.frames,'replaced_records':replaced,'diagnosed_nodes':diagnosed,
            'cpu_ms':cpu*1000,'encoding_ms':wire.encoding_s*1000,
            'construction_ms':construction_s*1000,'hash_storage_bytes':len(server._hashes),
            'estimated_10ms_rtt_ms':cpu*1000+wire.rounds*10,
            'estimated_50ms_rtt_ms':cpu*1000+wire.rounds*50}


def main():
    root = Path(__file__).resolve().parents[1]
    path = root/'data/raw/hop-finalDistribution.csv'
    expected=json.loads((root/'data/manifest.json').read_text())['sha256']
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('input SHA256 mismatch')
    with path.open() as f:
        reader=csv.DictReader(f); schema=reader.fieldnames
        rows=[json.dumps([row[k] for k in schema],separators=(',',':')).encode() for row in reader]
    methods=['full']+['fixed:'+str(x) for x in (1,2,4,8,16,32,64,128,256,512,1024)]+['lazyfixed:'+str(x) for x in (1,2,4,8,16,32,64,128,256,512,1024)]+['bisect:'+str(x) for x in (1,4,16,64)]+['cost:0','cost:1024','cost:16384']+['jump'+str(f)+':'+str(t) for f in (4,16,64) for t in (4,16)]
    results=[]
    for n in (64,256,1024,4096):
        for seed in (17,29):
            rng=random.Random(seed); records=rng.sample(rows,n)
            for mode,count in [('clean',0),('sparse1',1),('sparse8',8),('burst8',8),('dense',n//4)]:
                faults = list(range(n//2,n//2+count)) if mode=='burst8' else rng.sample(range(n),count)
                corrupted=list(records)
                for i in faults:
                    # Same length, avoiding trivial length-based fault location.
                    k=len(corrupted[i])//2
                    corrupted[i]=corrupted[i][:k]+bytes([corrupted[i][k]^1])+corrupted[i][k+1:]
                for codec in (['raw','zstd'] if zstandard else ['raw']):
                    # Rotate execution order, rather than always running candidate last.
                    order=list(methods); random.Random(f'{n}:{seed}:{mode}:{codec}').shuffle(order)
                    for method in order:
                        row=run_case(records,corrupted,method,codec)
                        row.update(seed=seed,mode=mode,faults=count)
                        results.append(row)
    out=root/'results/screening-repair'; out.mkdir(exist_ok=True,parents=True)
    (out/'results.json').write_text(json.dumps(results,indent=2)+'\n')
    with (out/'results.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(results[0]));w.writeheader();w.writerows(results)
    manifest={'source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'input_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'source_records':len(rows),
              'schema':schema,'cases':len(results),'method_order':'seeded shuffled; sequential',
              'boundaries':'Synthetic complete batch roots/corruption/requests; honest available recovery replica; trusted root provisioning not measured; no actual blockchain/network transport; RTT estimates are models; one timing per case is screening only.'}
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(manifest,indent=2))

if __name__=='__main__': main()
