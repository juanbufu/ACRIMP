"""Eager authenticated cut plus cheap, bounded refinement of failed blocks.

The initial exchange matches fixed chunking. Planning gets only received bytes,
authenticated mismatch locations and public network parameters. One additional
level is the default; there is no DP, future-fault input or whole-batch resampling.
This is a cost heuristic, not an optimal or novel-by-itself repair protocol.
"""
import math
import struct
import time

from acrimp.core import MerkleTree
from screening.repair import Wire, U, records_wire, records_read, span, verify_cut, zstandard


def choose_actions(pending, trusted, observed_records, n, depths, max_refinements,
                   ratio, codec, rtt_ms, bandwidth):
    """Return per-node fanouts (0 means replace) without clean/server inputs.

    The decision to add a round is collective: sum expected byte savings over
    all eligible failed nodes and charge one shared RTT, not one RTT per node.
    Codec warm-up is a conservative heuristic, not measured future data.
    """
    choices={pos:0 for pos in pending}
    initial_blocks=sum(1 for pos in trusted if pos in depths and depths[pos]==0)
    if len(pending)/max(1,initial_blocks)>=.75:
        return choices,{'reason':'dense_gate'}
    raw_sizes={}
    for pos in pending:
        left,width=span(pos,n)
        raw_sizes[pos]=4+sum(4+len(v) for v in observed_records[left:left+width])
    network_penalty=bandwidth*rtt_ms/1000
    eligible=[p for p in pending if depths[p]<max_refinements and span(p,n)[1]>1]
    optimistic=sum(raw_sizes[p]*ratio for p in eligible)
    if not eligible or optimistic <= network_penalty+120:
        return choices,{'reason':'cheap_gate','optimistic_bytes':optimistic,'round_penalty_bytes':network_penalty}
    compressor=zstandard.ZstdCompressor(level=3) if codec=='zstd' else None
    alternatives={};total_saving=0.
    # Occupancy is observed over the authenticated current cut. It cannot reveal
    # an exact error count. Full occupancy is deliberately treated as dense.
    current_blocks=sum(1 for pos in trusted if pos in depths and depths[pos]==0)
    occupancy=min(1.,len(pending)/max(1,current_blocks))
    faults_per_block=(-math.log1p(-occupancy)/occupancy) if 0<occupancy<1 else 4.
    for pos in eligible:
        left,width=span(pos,n)
        body=records_wire(observed_records[left:left+width])
        direct=len(compressor.compress(body)) if compressor else len(body)
        best_saving=0.;best_k=0
        for k in (2,4,8,16,32,64):
            if k>width:break
            occupied=max(1.,k*(-math.expm1(faults_per_block*math.log1p(-1/k))))
            warmup=48 if compressor else 4
            estimated_repair=occupied*(direct/k+warmup+14)
            estimated_diagnosis=32*k+18
            saving=direct+14-estimated_diagnosis-estimated_repair
            if saving>best_saving:
                best_saving=saving;best_k=k
        if best_k:
            alternatives[pos]=best_k;total_saving+=best_saving
    # Charge a shared additional round, framing, and a modest model-error margin.
    threshold=1.2*(network_penalty+120)
    if total_saving>threshold:
        choices.update(alternatives)
    return choices,{'reason':'refine' if any(choices.values()) else 'repair',
                    'expected_saving_bytes':total_saving,'threshold_bytes':threshold,
                    'observed_bad_fraction':occupancy,'estimated_faults_per_bad_block':faults_per_block}


def run_case(records, corrupted, initial_width=64, codec='zstd',rtt_ms=10,
             bandwidth_bytes_s=1_000_000,prior_fault_rate=.001,max_refinements=1,
             fault_in_cut=False,fault_in_diagnostics=False,fault_in_repair=False):
    # prior_fault_rate is compatibility only. This version uses observed cut
    # occupancy; it neither reads nor tunes on injected fault counts.
    n=len(records)
    if not n or n&(n-1) or len(corrupted)!=n:
        raise ValueError('requires complete power-of-two batch')
    if initial_width<1 or initial_width&(initial_width-1):
        raise ValueError('initial width must be a power of two')
    if rtt_ms<0 or bandwidth_bytes_s<=0 or max_refinements<0:
        raise ValueError('invalid policy inputs')
    construction_start=time.perf_counter();server=MerkleTree(records)
    construction_ms=(time.perf_counter()-construction_start)*1000
    wire=Wire(server.root,n,codec);start=time.perf_counter()
    width=min(initial_width,n);cut_base=n//width
    wire.transfer(b'Q'+U.pack(n)+U.pack(cut_base));wire.rounds+=1
    data=records_wire(corrupted)
    cut=[] if cut_base==1 else [server.node(cut_base+i) for i in range(cut_base)]
    if cut and fault_in_cut:cut[0]=bytes([cut[0][0]^1])+cut[0][1:]
    initial=wire.transfer(U.pack(len(data))+data+U.pack(len(cut))+b''.join(cut))
    length=U.unpack_from(initial)[0];observed_records=records_read(initial[4:4+length]);offset=4+length
    count=U.unpack_from(initial,offset)[0];offset+=4
    if len(observed_records)!=n or count!=len(cut) or len(initial)!=offset+count*32:
        raise ValueError('invalid initial response')
    observed=MerkleTree(observed_records)
    if count:
        cut=[initial[offset+32*i:offset+32*(i+1)] for i in range(count)]
        verify_cut(server.root,cut)
        trusted={cut_base+i:digest for i,digest in enumerate(cut)}
    else:trusted={1:server.root}
    pending=[p for p,h in trusted.items() if observed.node(p)!=h]
    depths={p:0 for p in trusted}
    initial_bytes=wire.bytes
    # Ratio observed from actual first response (includes proof/framing, hence
    # intentionally slightly overestimates data-only compression on narrow cuts).
    ratio=min(1.,initial_bytes/max(1,len(data))) if codec=='zstd' else 1.
    policy_s=0.;decision_log=[];diagnosed=0;replaced=0;recovered=0
    while pending:
        policy_start=time.perf_counter()
        actions,reason=choose_actions(pending,trusted,observed_records,n,depths,max_refinements,
                                      ratio,codec,rtt_ms,bandwidth_bytes_s)
        policy_s+=time.perf_counter()-policy_start
        decision_log.append({'nodes':len(pending),'refined_nodes':sum(k>0 for k in actions.values()),**reason})
        requests=[(b'D' if actions[p] else b'R',p,actions[p]) for p in pending]
        request=wire.transfer(U.pack(len(requests))+b''.join(op+U.pack(p)+(U.pack(k) if op==b'D' else b'') for op,p,k in requests))
        offset=4;parsed=[]
        if U.unpack_from(request)[0]!=len(requests):raise ValueError('request count')
        for _ in requests:
            op=request[offset:offset+1];pos=U.unpack_from(request,offset+1)[0];offset+=5
            k=U.unpack_from(request,offset)[0] if op==b'D' else 0
            if op==b'D':offset+=4
            parsed.append((op,pos,k))
        if offset!=len(request) or parsed!=requests:raise ValueError('request mismatch')
        reply=bytearray(U.pack(len(requests)))
        for op,pos,k in requests:
            if op==b'R':
                left,w=span(pos,n);payload=records_wire(records[left:left+w])
                if fault_in_repair:payload=payload[:-1]+bytes([payload[-1]^1])
            else:
                payload=U.pack(k)+b''.join(server.node(pos*k+j) for j in range(k))
                if fault_in_diagnostics:payload=payload[:4]+bytes([payload[4]^1])+payload[5:]
            reply.extend(op+U.pack(pos)+U.pack(len(payload))+payload)
        response=wire.transfer(bytes(reply));wire.rounds+=1
        if U.unpack_from(response)[0]!=len(requests):raise ValueError('response count')
        offset=4;next_pending=[]
        for expected_op,expected_pos,k in requests:
            op=response[offset:offset+1];pos,size=struct.unpack_from('>II',response,offset+1);offset+=9
            payload=response[offset:offset+size];offset+=size
            if (op,pos)!=(expected_op,expected_pos):raise ValueError('unexpected response')
            if op==b'R':
                left,w=span(pos,n);fresh=records_read(payload)
                if len(fresh)!=w or MerkleTree(fresh).root!=trusted[pos]:raise ValueError('unauthenticated replacement')
                recovered+=sum(a!=b for a,b in zip(observed_records[left:left+w],fresh))
                observed_records[left:left+w]=fresh;replaced+=w
            else:
                if len(payload)!=4+k*32 or U.unpack_from(payload)[0]!=k:raise ValueError('wrong child count')
                children=[payload[4+32*j:4+32*(j+1)] for j in range(k)]
                verify_cut(trusted[pos],children);diagnosed+=1
                for j,digest in enumerate(children):
                    child=pos*k+j;trusted[child]=digest;depths[child]=depths[pos]+1
                    if observed.node(child)!=digest:next_pending.append(child)
        if offset!=len(response):raise ValueError('trailing bytes')
        pending=next_pending
    if MerkleTree(observed_records).root!=server.root:raise ValueError('final root mismatch')
    cpu_ms=(time.perf_counter()-start)*1000
    return {'method':'eager_adaptive','initial_width':initial_width,'codec':codec,'n':n,
            'total_bytes':wire.bytes,'initial_bytes':initial_bytes,'repair_bytes':wire.bytes-initial_bytes,
            'rounds':wire.rounds,'frames':wire.frames,'replaced_records':replaced,'diagnosed_nodes':diagnosed,
            'cpu_ms':cpu_ms,'policy_ms':policy_s*1000,'encoding_ms':wire.encoding_s*1000,
            'construction_ms':construction_ms,'hash_storage_bytes':len(server._hashes),
            'rtt_ms':rtt_ms,'bandwidth_bytes_s':bandwidth_bytes_s,'max_refinements':max_refinements,
            'modeled_total_ms':cpu_ms+wire.rounds*rtt_ms+wire.bytes/bandwidth_bytes_s*1000,
            'recovered_changed_records':recovered,'decision_log':decision_log}
