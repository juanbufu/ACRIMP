"""Fixed incremental exact directory with a cheap valid wire codec: raw 20-byte addresses (gzip store mode)."""
import csv
import gzip
import json
import statistics
import sys
import time
from replay import HERE,REGISTRY,addr,bench,hash_bytes,leaf,load_logs,MerkleTree

def packet(keys):
    return b'\0'+gzip.compress(b''.join(keys),compresslevel=0,mtime=0)

def run():
    seq=[json.loads(l) for l in gzip.decompress((HERE/'whole-inputs.jsonl.gz').read_bytes()).splitlines()]
    logs=load_logs(); keep=(); pending=(); bindings={}; leaves={}
    with (HERE/'flat.csv').open('w') as output:
        writer=csv.DictWriter(output,fieldnames=['index','wire','online_cpu_ms','cold_packet_bytes']);writer.writeheader()
        for i,r in enumerate(seq):
            keys=[bytes.fromhex(k[2:]) for f,k in r['bindings']]
            if i:
                ordered=sorted(bindings);tree=MerkleTree([leaves[k] for k in ordered])
                ctx=dict(root=tree.root.hex(),base=tree.base,count=len(ordered),chain=10,registry=REGISTRY,pre_tx=r['tx'],dataset='active Farcaster Register events indexed by current custody')
                src=bench.Source(ordered,bindings,tree,ctx,0);q=bench.prepare_query((),keys,r['tx'])
                cpus=[];wires=[]
                for repeat in range(3):
                    t=time.process_time()
                    packed=packet(ordered);dig=hash_bytes(packed)
                    method=bench.Method('exact',packed,dig,ordered,ctx['root'],0)
                    predicted=tuple(sorted((*keep,*pending)))
                    ans=hash_bytes(packet(predicted))
                    if ans==method.digest and len(predicted)==ctx['count']:
                        method.retained=bench.Retained(ctx['root'],'exact',dig,predicted)
                        warm=True
                    else:
                        warm=False
                    prep=bench.elapsed_ms(t)
                    met=bench.measure(src,method,q,cached=warm)
                    assert warm and met['hits']==met['result_rows']==0
                    wires.append(met['total_bytes'])
                    cpus.append(prep+met['client_ms']+met['server_ms'])
                assert len(set(wires))==1
                writer.writerow(dict(index=i,wire=wires[0],online_cpu_ms=statistics.median(cpus),cold_packet_bytes=len(packed)))
                keep=predicted
                if i in (123,940):
                    bad=predicted[:-1]
                    assert hash_bytes(packet(bad))!=dig
                    # If cache verification fails, the original verifier accepts the complete flat-mode fallback.
                    assert bench.measure(src,method,q,cached=False)['hits']==0
                if i%50==0:output.flush();print('flat',i,flush=True)
            pending=tuple(keys)
            for fid,k in r['bindings']:
                key=bytes.fromhex(k[2:]);li,f=logs[r['tx'],key];assert f==fid and key not in bindings
                row=dict(fid=fid,to=k,chain_id=10,block_number=r['block'],log_index=li,transaction_hash=r['tx'])
                entry={bench.row_id(row):row}; bindings[key]=entry;leaves[key]=leaf(k,entry)
if __name__=='__main__':run()
