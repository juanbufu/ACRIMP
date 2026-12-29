"""Replay first hour of the real OP Farcaster registry migration against the same pre-update roots."""
import csv
import gzip
import json
import random
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))
from acrimp.core import MerkleTree
from queryscreen import adaptive_bench as bench
from queryscreen.adaptive_rule import METHODS
from queryscreen.bootstrap import addr, hash_bytes, packed_keys, response, split_wire, unpack_keys
from queryscreen.real_access_bench import observed_menu
from queryscreen.recovery_auth import encode, leaf

SELECTOR = '0x8d8043e2'
REGISTRY = '0x00000000fc6c5f01fc30151999387bb99a9f489b'
MIGRATOR = '0x2d93c2f74b2c4697f9ea85d0450148aa45d4d5a2'


def read_calls():
    rows=[]
    for i in range(1, 4):
        doc=json.loads(gzip.decompress((HERE/f'migrate-page-{i}.json.gz').read_bytes()))
        assert doc['message']=='OK'
        rows.extend(doc['result'])
    assert len(rows)==len({r['hash'] for r in rows}) and rows==sorted(rows, key=lambda r:(int(r['blockNumber']),int(r['transactionIndex'])))
    assert set(r['input'][:10] for r in rows[:2])=={'0x033e2cb3','0xf2fde38b'}
    rows=rows[2:]
    start=int(rows[0]['timeStamp'])
    assert int(rows[-1]['timeStamp']) >= start+3600
    return [r for r in rows if int(r['timeStamp']) < start+3600]


def decode(r):
    if "bindings" in r:
        return [(fid,bytes.fromhex(k[2:])) for fid,k in r["bindings"]]
    assert r['input'][:10]==SELECTOR and r['to']==REGISTRY and r['from']==MIGRATOR and r['isError']=='0'
    raw=bytes.fromhex(r['input'][10:])
    assert len(raw)%32==0
    words=[int.from_bytes(raw[i:i+32], 'big') for i in range(0,len(raw),32)]
    assert words[0]==64 and len(words)==3+2*words[2]
    pairs=[(words[i], words[i+1].to_bytes(20,'big')) for i in range(3,len(words),2)]
    assert len(set(k for f,k in pairs))==len(set(f for f,k in pairs))==len(pairs)
    return pairs


def empty_witness(call, pairs):
    query=bench.prepare_query((), [k for _,k in pairs], call['hash'])
    t=time.process_time()
    meta=dict(registry=REGISTRY, chain=10, root=hash_bytes(b'empty registry'), count=0, pre_tx=call['hash'], list_sha=query.digest)
    request=encode(dict(registry=REGISTRY, roster=call['hash']))
    packet=response([encode(meta),query.packet,b'',b'',b''])
    header,items,*rest=split_wire(packet)
    decoded=unpack_keys(items,20)
    assert json.loads(header)==meta and not any(rest) and decoded==sorted(set(decoded)) and hash_bytes(b''.join(decoded))==query.digest
    return dict(bytes=len(request)+len(packet), common_cpu_ms=bench.elapsed_ms(t)+query.setup_ms)


def load_logs():
    result={}
    for path in (HERE/'events').glob('*.json.gz'):
        for b,li,tx,topics,data in json.loads(gzip.decompress(path.read_bytes())):
            if topics[0]=='0xf2e19a901b0748d8b08e428d0468896a039ac751ec4fec49b44b7b9c28097e45':
                result[(tx,bytes.fromhex(topics[1][26:]))]=(li,int(topics[2],16))
    return result


def verified_mirror(old,pending,source,exact):
    # Only previously delivered address rosters are used. The locally predicted update
    # is accepted only if the current independently trusted exact-directory digest verifies.
    start=time.process_time()
    keys=tuple(sorted((*old,*pending)))
    packet=packed_keys(keys,20)
    if hash_bytes(packet)!=exact.digest or len(keys)!=source.context['count']:
        return None, bench.elapsed_ms(start)
    return bench.Retained(source.context['root'],'exact',exact.digest,keys), bench.elapsed_ms(start)


def run(repeats=3, start=0, end=None):
    if end is None:
        calls=read_calls()
        assert json.loads((HERE/'rpc-audit.json').read_text())['calls']==len(calls)
    else:
        seq=[json.loads(l) for l in gzip.decompress((HERE/'whole-inputs.jsonl.gz').read_bytes()).splitlines()]
        assert json.loads((HERE/'whole-rpc-audit.json').read_text())['calls']==len(seq)
        calls=[dict(r,hash=r['tx'],blockNumber=r['block'],timeStamp=0) for r in seq[:end]]

    logs=load_logs()
    bindings={}
    leaves={}
    mirror=()
    pending=()
    empty=None
    manifest=[]
    writer=None
    with (HERE/('costs.csv' if end is None else f'costs-{start}-{end}.csv')).open('w') as output:
        for i, r in enumerate(calls):
            pairs=decode(r)
            keys=[k for _,k in pairs]
            assert all(k not in bindings for k in keys)
            manifest.append(dict(i=i, source_n=len(bindings), block=int(r['blockNumber']),tx=r['hash'],
                                 ts=int(r['timeStamp']), q=len(keys),bindings=[(fid,addr(k)) for fid,k in pairs]))
            # Batch zero initializes an empty registry; measured segment begins with first nonempty prestate.
            if not i:
                empty=empty_witness(r,pairs)
            if i and i>=start:
                if i==start:
                    # All preceding proposals were delivered in original order. Current pending
                    # is still speculative until this source's authenticated directory check.
                    previous=set(pending)
                    mirror=tuple(sorted(k for k in bindings if k not in previous))
                t=time.process_time()
                ordered=sorted(bindings)
                tree=MerkleTree([leaves[k] for k in ordered])
                context=dict(root=tree.root.hex(),base=tree.base,count=len(ordered),chain=10,registry=REGISTRY, pre_tx=r['hash'],dataset='active Farcaster Register events indexed by current custody')
                source=bench.Source(ordered,bindings,tree,context,bench.elapsed_ms(t))
                query=bench.prepare_query((),keys,r['hash'])
                # Gold for this anti-join is independently fixed by each successful on-chain HasId check.
                actions={p:observed_menu(p,len(ordered),len(keys),True) for p in ('history','threshold')}
                planner={}
                for p in actions:
                    t=time.process_time_ns()
                    for _ in range(100): observed_menu(p,len(ordered),len(keys),True)
                    planner[p]=(time.process_time_ns()-t)/100e6
                kernels={}
                for rep in range(repeats):
                    order=list(METHODS)
                    random.Random((i<<5)+rep).shuffle(order)
                    for m in order:
                        method=bench.build_method(source,m)
                        met=bench.measure(source,method,query)
                        assert met['hits']==met['result_rows']==0
                        kernels.setdefault(m,[]).append((met['total_bytes'],method.setup_ms+met['server_ms']+met['client_ms']))
                        if m=='exact':
                            retained, extra=verified_mirror(mirror,pending,source,method)
                            assert retained is not None
                            method.retained=retained
                            warm=bench.measure(source,method,query,cached=True)
                            assert warm['hits']==warm['result_rows']==0
                            kernels.setdefault('incremental-exact',[]).append((warm['total_bytes'],extra+method.setup_ms+warm['server_ms']+warm['client_ms']))
                            if i==len(calls)-1 and rep==0:
                                memory=dict(keys=len(retained.directory),packed_key_bytes=len(retained.directory)*20,
                                    tuple_and_keys_bytes=sys.getsizeof(retained.directory)+sum(sys.getsizeof(k) for k in retained.directory),
                                    bloom8_payload_bytes=len(ordered), rolling_pending_keys=len(pending))
                                (HERE/('memory.json' if end is None else f'memory-{end}.json')).write_text(json.dumps(memory,indent=2)+'\n')
                        if i==len(calls)-1 and rep==0:
                            # Non-benchmark positive control checks complete FID payload for a known registered custody address.
                            gold_key=ordered[len(ordered)//2]
                            control=bench.prepare_query((),[gold_key], 'diagnostic-positive')
                            control.gold=bindings[gold_key]
                            assert bench.measure(source,method,control)['hits']==1
                mirror=retained.directory
                actions['strong-threshold']=('boundary' if len(keys)*512<=len(ordered) else 'bloom8')
                planner['strong-threshold']=planner['threshold']
                for p,m in {**{m:m for m in (*METHODS,'incremental-exact')},**actions}.items():
                    samples=kernels[m]
                    assert len(set(b for b,c in samples))==1
                    online=statistics.median(c for b,c in samples)+planner.get(p,0)
                    row=dict(index=i,tx=r['hash'],n=len(ordered),q=len(keys),policy=p,method=m,wire=samples[0][0],online_cpu_ms=online,
                             planner_ms=planner.get(p,0),common_source_ms=source.setup_ms,common_roster_ms=query.setup_ms)
                    if not writer:
                        writer=csv.DictWriter(output,fieldnames=row);writer.writeheader()
                    writer.writerow(row)
                if i%25==0:output.flush();print('completed',i,flush=True)
            pending=tuple(keys)
            for fid,k in pairs:
                li,emit_fid=logs[r['hash'],k]
                assert emit_fid==fid
                row=dict(fid=fid,to=addr(k),chain_id=10,block_number=int(r['blockNumber']),log_index=li,transaction_hash=r['hash'])
                entry={bench.row_id(row):row}
                bindings[k]=entry
                leaves[k]=leaf(addr(k),entry)
    if end is not None:return
    (HERE/'empty.json').write_text(json.dumps(empty,indent=2)+'\n')
    (HERE/'access.jsonl.gz').write_bytes(gzip.compress((''.join(json.dumps(r,separators=(',',':'))+'\n' for r in manifest)).encode(),mtime=0))

if __name__=='__main__':
    run(*map(int,sys.argv[1:]))
