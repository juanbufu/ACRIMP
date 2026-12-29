"""Causal cost-guided authenticated repair, isolated from the frozen screen.

Policy receives only initial observed bytes, public network assumptions and
verified mismatching subtree positions. It never sees pristine records or an
injected fault list. Cost model is a heuristic: iid placement within each bad
subtree, approximate compressed packet sizes, equal-depth child work. Actual
wire bytes/rounds and policy CPU are measured separately from this prediction.
"""
import functools
import math
import time
import struct

from acrimp.core import MerkleTree
from screening.repair import Wire, U, records_wire, records_read, span, verify_cut, zstandard


class AdaptivePolicy:
    def __init__(self, observed_records, codec='zstd', rtt_ms=10,
                 bandwidth_bytes_s=1_000_000, prior_fault_rate=.001):
        if rtt_ms < 0 or bandwidth_bytes_s <= 0 or not 0 <= prior_fault_rate <= 1:
            raise ValueError('invalid network/prior parameters')
        self.n = len(observed_records)
        self.rtt_s = rtt_ms/1000
        self.bandwidth = bandwidth_bytes_s
        self.fault_count = {1:max(1.,self.n*prior_fault_rate)}
        self.decisions = []
        self.observations = []
        self.payload = {}
        compressor = zstandard.ZstdCompressor(level=3) if codec == 'zstd' else None
        # Observe only already-received bytes; sample the same public positions
        # regardless of unknown fault locations. Include this computation in CPU.
        width = 1
        while width <= self.n:
            starts = sorted({0,(self.n-width)//2,self.n-width})
            costs=[]
            for start in starts:
                body = records_wire(observed_records[start:start+width])
                costs.append(len(compressor.compress(body)) if compressor else len(body))
            self.payload[width]=sum(costs)/len(costs)
            width *= 2
        self._solve = functools.lru_cache(maxsize=10000)(self._solve_uncached)

    def _solve_uncached(self, width, faults):
        # bytes below exclude one shared request+response header per RTT;
        # child payloads multiply by expected affected children, RTT does not.
        repair=(self.payload[width]+18,1,0)
        def objective(plan):
            payload,rounds,_=plan
            return (payload+120*rounds)/self.bandwidth + rounds*self.rtt_s
        best=repair
        for fanout in (2,4,8,16,32,64,128,256):
            if fanout > width:
                break
            child_width=width//fanout
            affected=min(float(fanout),float(width),fanout*(-math.expm1(faults*math.log1p(-1/fanout))))
            affected=max(1.,affected)
            child_faults=round(min(float(child_width),max(1.,faults/affected)),2)
            child=self._solve(child_width,child_faults)
            split=(22+fanout*32+affected*child[0],1+child[1],fanout)
            if objective(split) < objective(best):
                best=split
        return best

    def decide(self, node, width):
        faults=round(min(float(width),self.fault_count.get(node,1.)),2)
        payload,rounds,fanout=self._solve(width,faults)
        self.decisions.append({'node':node,'width':width,'estimated_faults':faults,
                               'fanout':fanout,'estimated_payload_bytes':payload,
                               'estimated_remaining_rounds':rounds})
        return fanout

    def observe(self, parent, fanout, bad_children, child_width):
        # Occupancy inversion uses authenticated mismatch count, not clean data.
        # When every child is bad, use a conservative lower bound rather than
        # infinite density. The model is expressly not a statistical guarantee.
        count=len(bad_children)
        if count == 0:
            raise ValueError('bad parent cannot have all matching children')
        if count < fanout:
            estimated=math.log1p(-count/fanout)/math.log1p(-1/fanout)
        else:
            estimated=max(float(count),self.fault_count.get(parent,float(count)))
        per_child=min(float(child_width),max(1.,estimated/count))
        for child in bad_children:
            self.fault_count[child]=per_child
        self.observations.append({'parent':parent,'fanout':fanout,'failed_children':count,
                                  'estimated_faults_per_failed_child':per_child})


def run_case(records, corrupted, codec='zstd', rtt_ms=10,
             bandwidth_bytes_s=1_000_000, prior_fault_rate=.001,
             fault_in_diagnostics=False, fault_in_repair=False):
    n=len(records)
    if not n or n & (n-1) or len(corrupted) != n:
        raise ValueError('requires complete power-of-two batch')
    construction_start=time.perf_counter()
    server=MerkleTree(records)
    construction_ms=(time.perf_counter()-construction_start)*1000
    wire=Wire(server.root,n,codec)
    start=time.perf_counter()
    wire.transfer(b'Q'+U.pack(n)+U.pack(1));wire.rounds+=1
    data=records_wire(corrupted)
    response=wire.transfer(U.pack(len(data))+data+U.pack(0))
    length=U.unpack_from(response)[0]
    observed_records=records_read(response[4:4+length])
    if len(observed_records)!=n or response[4+length:] != U.pack(0):
        raise ValueError('invalid initial batch')
    observed=MerkleTree(observed_records)
    initial_bytes=wire.bytes
    trusted={1:server.root}
    pending=[] if observed.root==server.root else [1]
    policy=None;policy_s=0.;replaced=0;diagnosed=0;repaired_bad_leaf_count=0
    if pending:
        policy_start=time.perf_counter()
        policy=AdaptivePolicy(observed_records,codec,rtt_ms,bandwidth_bytes_s,prior_fault_rate)
        policy_s+=time.perf_counter()-policy_start
    while pending:
        requests=[]
        for pos in pending:
            _,width=span(pos,n)
            policy_start=time.perf_counter();fanout=policy.decide(pos,width)
            policy_s+=time.perf_counter()-policy_start
            requests.append((b'D' if fanout else b'R',pos,fanout))
        request=wire.transfer(U.pack(len(requests))+b''.join(op+U.pack(pos)+U.pack(k) for op,pos,k in requests))
        parsed=[(request[4+9*i:5+9*i],*struct.unpack_from('>II',request,5+9*i)) for i in range(len(requests))]
        if parsed!=requests:
            raise ValueError('request mismatch')
        reply=bytearray(U.pack(len(requests)))
        for op,pos,k in requests:
            if op==b'R':
                left,width=span(pos,n)
                payload=records_wire(records[left:left+width])
                if fault_in_repair:
                    payload=payload[:-1]+bytes([payload[-1]^1])
            else:
                payload=U.pack(k)+b''.join(server.node(pos*k+j) for j in range(k))
                if fault_in_diagnostics:
                    payload=payload[:4]+bytes([payload[4]^1])+payload[5:]
            reply.extend(op+U.pack(pos)+U.pack(len(payload))+payload)
        decoded=wire.transfer(bytes(reply));wire.rounds+=1
        if U.unpack_from(decoded)[0]!=len(requests):
            raise ValueError('response count')
        offset=4;next_pending=[]
        for expected_op,expected_pos,k in requests:
            op=decoded[offset:offset+1];pos,length=struct.unpack_from('>II',decoded,offset+1);offset+=9
            payload=decoded[offset:offset+length];offset+=length
            if (op,pos)!=(expected_op,expected_pos):
                raise ValueError('unexpected response')
            if op==b'R':
                left,width=span(pos,n);fresh=records_read(payload)
                if len(fresh)!=width or MerkleTree(fresh).root!=trusted[pos]:
                    raise ValueError('unauthenticated replacement')
                # Only after authentication may diagnostic history compare old
                # and recovered values. The planner never receives this count.
                repaired_bad_leaf_count+=sum(a!=b for a,b in zip(observed_records[left:left+width],fresh))
                observed_records[left:left+width]=fresh;replaced+=width
            else:
                if len(payload)!=4+32*k or U.unpack_from(payload)[0]!=k:
                    raise ValueError('wrong child count')
                children=[payload[4+32*j:4+32*(j+1)] for j in range(k)]
                verify_cut(trusted[pos],children)
                diagnosed+=1;bad=[]
                for j,digest in enumerate(children):
                    child=pos*k+j;trusted[child]=digest
                    if observed.node(child)!=digest:
                        bad.append(child)
                _,width=span(pos,n)
                policy_start=time.perf_counter();policy.observe(pos,k,bad,width//k)
                policy_s+=time.perf_counter()-policy_start
                next_pending.extend(bad)
        if offset!=len(decoded):
            raise ValueError('trailing response bytes')
        pending=next_pending
    if MerkleTree(observed_records).root!=server.root:
        raise ValueError('final root mismatch')
    cpu_ms=(time.perf_counter()-start)*1000
    return {'method':'adaptive','codec':codec,'n':n,'total_bytes':wire.bytes,
            'initial_bytes':initial_bytes,'repair_bytes':wire.bytes-initial_bytes,
            'rounds':wire.rounds,'frames':wire.frames,'replaced_records':replaced,
            'diagnosed_nodes':diagnosed,'cpu_ms':cpu_ms,'policy_ms':policy_s*1000,
            'encoding_ms':wire.encoding_s*1000,'construction_ms':construction_ms,
            'hash_storage_bytes':len(server._hashes),'rtt_ms':rtt_ms,
            'bandwidth_bytes_s':bandwidth_bytes_s,'prior_fault_rate':prior_fault_rate,
            'modeled_total_ms':cpu_ms+wire.rounds*rtt_ms+wire.bytes/bandwidth_bytes_s*1000,
            'recovered_changed_records':repaired_bad_leaf_count,
            'decision_log':policy.decisions if policy else [],
            'observation_log':policy.observations if policy else []}
