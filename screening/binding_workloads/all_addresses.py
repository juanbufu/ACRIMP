"""Scan every audited address once against the same cold, authenticated end snapshot."""
import argparse
import gzip
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import partial
from hashlib import sha256

from screening.daily_binding import auth, replay
from . import bench, omit, policies, rival
from .partial import execute_partial

OUT=bench.OUT.parent/'binding-full'
DATA=replay.ROOT/'data/raw/farcaster-full'
BLOCK=115922649
POINT=('points',policies.NEVER)
Q8=('q_threshold',8)
METHODS={'points':(POINT,replay.execute),'signed-mask':(POINT,execute_partial),'q8':(Q8,replay.execute),
         'omit-q8':(Q8,omit.execute),'omit-page':(('incremental',1),partial(omit.execute,reuse=False)),
         'mirror-ref':(POINT,rival.execute_ref)}

def setup():
    global values,ordered
    with gzip.open(DATA/'final-eth-calls.jsonl.gz','rt') as f:
        pairs=[(replay.address(k),v) for k,v in map(json.loads,f)]
    values=dict(pairs)
    assert len(values)==len(pairs)==332091 and sum(not v for v in values.values())==5102
    ordered={'sorted':sorted(values),'shuffled':sorted(values,key=lambda k:(sha256(k).digest(),k))}

def run(task):
    order,name=task
    keys=ordered[order]
    # Snapshot parsing and workload assembly are offline inputs; index initialization is timed.
    base={k:v for k,v in values.items() if v}
    rows=[replay.Row(BLOCK,0,0,'','scan',tuple(keys[i:i+128]),(),
                     tuple(values[k] for k in keys[i:i+128])) for i in range(0,len(keys),128)]
    assert sum(len(r.q) for r in rows)==len(values) and len(rows)==2595
    begin=replay.NOW()
    state=auth.State(base)
    history={(s,state.shard_root(s)):state.page(s) for s in range(256)}
    index=replay.NOW()-begin
    config,fn=METHODS[name];start=replay.NOW()
    client=policies.make_client(*config);memo=replay.NodeMemo(True)
    acc=Counter(setup_ns=replay.NOW()-start)
    def result(complete):
        return dict(order=order,strategy=name,complete=complete,bytes=acc['request_B']+acc['reply_B'],
                    query_ns=acc['client_ns']+acc['server_ns'],total_ns=index+acc['setup_ns']+acc['client_ns']+acc['server_ns'],
                    index_ns=index,proof_root=state.root.hex(),block=BLOCK,cache_limit=replay.LIMIT,**acc)
    for i,row in enumerate(rows):
        d=fn(row,client,memo,state,history)
        peak=d.pop('peak_cache_B');d.pop('cache_B')
        assert peak<=replay.LIMIT
        acc['peak_B']=max(acc['peak_B'],peak)
        acc.update(d)
        acc.update(calls=1,keys=len(row.q),absent=sum(v==0 for v in row.truth))
        if order=='shuffled' and name=='omit-page' and (i+1)%50==0:
            bench.write_csv(OUT/'addresses-page-progress.csv',[result(False)])
    assert acc['keys']==332091 and acc['absent']==5102
    return result(True)

def main():
    p=argparse.ArgumentParser();p.add_argument('--workers',type=int,default=3);args=p.parse_args()
    work=[('shuffled','omit-page')]
    work += [(order,name) for order in ('sorted','shuffled') for name in METHODS if (order,name) not in work]
    results=[]
    with ProcessPoolExecutor(args.workers,initializer=setup) as pool:
        for f in as_completed([pool.submit(run,t) for t in work]):
            r=f.result();results.append(r)
            print(r['order'],r['strategy'],r['bytes'],r['total_ns']/1e9,flush=True)
            bench.write_csv(OUT/'addresses-summary.csv',sorted(results,key=lambda v:(v['order'],v['strategy'])))
    assert len(results)==len(work) and len({r['proof_root'] for r in results})==1
    bench.write_csv(OUT/'addresses-page-progress.csv',[r for r in results if r['order']=='shuffled' and r['strategy']=='omit-page'])
if __name__=='__main__':main()
