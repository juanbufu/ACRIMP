"""Continuous 90-day natural query sessions; wait for checked daily input when streaming."""
import argparse
from collections import Counter
import gzip
import json
import time
from screening.daily_binding import auth, replay
from . import bench, native_full, omit, partial, policies, rival

ARMS={'point':replay.execute,'legacy_partial':partial.execute_partial,'root_omit':omit.execute,'mirror_ref':rival.execute_ref}
DATA=native_full.NEW/'decoded'
OUT=bench.OUT.with_name('binding-full')

def run(wait,rep):
    initial=json.load(gzip.open(native_full.NEW.with_name('farcaster-full')/'initial.json.gz'))
    mapping={replay.address(a):v for a,v in initial.items()}
    del initial
    clock=replay.NOW()
    state=auth.State(mapping)
    init=replay.NOW()-clock
    del mapping
    # All four are point-only, including the root-omission path. None can request a page delta.
    class NoPageHistory(dict):
        def get(self,*args):
            raise AssertionError('page mode unexpectedly used')
    history=NoPageHistory()
    sessions={}
    for name in ARMS:
        st=replay.NOW()
        c=policies.WorkloadClient('points',65535)
        n=replay.NOW()
        sm=replay.NodeMemo(True)
        sessions[name]=c,sm,n-st,replay.NOW()-n
    seen=0
    output=[]
    for day in range(90):
        path=DATA/f'{day:02}-reads.jsonl.gz'
        audit=DATA/f'{day:02}-audit.json'
        while not (path.exists() and audit.exists()):
            if not wait:raise FileNotFoundError(path)
            time.sleep(2)
        stats={k:Counter() for k in ARMS}
        if day==0:
            for k,(c,sm,ct,st) in sessions.items():
                stats[k].update(index_init_ns=init,client_ns=ct,server_ns=st,setup_ns=ct+st)
        with gzip.open(path,'rt') as rows:
            for l in rows:
                d=json.loads(l)
                row=replay.Row(d['b'],d['txi'],d['i'],d['tx'],d['kind'],tuple(map(replay.address,d['q'])),
                    tuple((replay.address(k),v) for k,v in d['writes']),tuple(d['expected']))
                for name in replay.round_robin(list(ARMS),seen+rep):
                    c,sm,*_=sessions[name]
                    r=ARMS[name](row,c,sm,state,history)
                    peak=r.pop('peak_cache_B')
                    r.pop('cache_B')
                    assert peak<=replay.LIMIT
                    stats[name].update(r)
                    stats[name]['peak_cache_B']=max(stats[name]['peak_cache_B'],peak)
                extra=[[(replay.address(k),v) for k,v in d[key]] for key in ('tentative','undo') if key in d]
                if row.writes or extra:
                    st=replay.NOW()
                    if row.writes:state.update(row.writes)
                    for edits in extra:state.update(edits)
                    dt=replay.NOW()-st
                    for vals in stats.values():
                        vals['update_ns']+=dt
                        vals['versions']+=bool(row.writes)
                        vals['transient_versions']+=len(extra)
                seen+=1
        manifest=json.loads(audit.read_text())
        for k,v in stats.items():
            assert v['versions']==manifest['writes']
            v['bytes']=v['request_B']+v['reply_B']
            v['total_ns']=v['client_ns']+v['server_ns']+v['index_init_ns']+v['update_ns']
            v['query_ns']=v['client_ns']+v['server_ns']-v['setup_ns']
            output.append(dict(day=day,rep=rep,strategy=k,calls=manifest['query_count'],keys=manifest['key_reads'],**v))
        bench.write_csv(OUT/f'native-90d-daily-{rep}.csv',output)
        print(rep,day,seen,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--wait',action='store_true');p.add_argument('--rep',type=int,default=0)
    a=p.parse_args();run(a.wait,a.rep)
