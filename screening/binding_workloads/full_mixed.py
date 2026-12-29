"""One online routing rule over one map, complete 72h and 90d updates."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from hashlib import sha256

from screening.daily_binding import auth, replay
from . import bench, full90, full_grid, omit, read_rich, rival, schedules

ARMS={
    'points':('points',65535,replay.execute),
    'incremental':('incremental',1,replay.execute),
    'refetch':('refetch',1,replay.execute),
    'freq32':('freq_threshold',32,replay.execute),
    'q32':('q_threshold',32,replay.execute),
    'mirror-ref':('points',65535,rival.execute_ref),
    'mirror-zlib':('points',65535,rival.execute_deflate),
    'omit-page':('incremental',1,partial(omit.execute,reuse=False)),
    'omit-q8':('q_threshold',8,omit.execute),
    'omit-q32':('q_threshold',32,omit.execute),
    'dual':('incremental',1,None),
}
OUT=full90.OUT


class Dual:
    """Independent point and page sessions; charge their combined persistent footprint."""
    def __init__(self):
        self.point=read_rich.factory('points',65535)
        self.point_server=replay.NodeMemo(True)
        self.page=read_rich.factory('incremental',1)
        self.page_server=replay.NodeMemo(True)
        # The point side never acquires pages or a compressor. Include adapter state.
        self.reserve=self.point.size+1024
        self.page.size+=self.reserve
        self.page.peak=self.page.size
        assert self.page.size<=replay.LIMIT

    def run(self,row,state,history):
        t=replay.NOW()
        frequent=Counter(k[0] for k in row.q)
        tag=bytes([max(frequent.values())>=8])
        client_cpu=replay.NOW()-t
        t=replay.NOW()
        code=tag[0]
        dispatch_cpu=replay.NOW()-t
        if code:
            d=omit.execute(row,self.page,self.page_server,state,history,reuse=False)
        else:
            d=rival.execute_ref(row,self.point,self.point_server,state,history)
        assert self.point.size+1024==self.reserve
        extra=d.get('retries',0)
        d['client_ns']+=client_cpu
        d['server_ns']+=dispatch_cpu
        if extra:
            t=replay.NOW()
            retry_tag=bytes([code])
            assert retry_tag[0]==code
            d['client_ns']+=replay.NOW()-t
        d['routing_B']=len(tag)*(1+extra)
        d['request_B']+=d['routing_B']
        d['dense_calls']=code
        d['cache_B']=self.page.size
        d['peak_cache_B']=self.page.peak
        return d


def long_schedule(initial):
    sampler=schedules.AddressSampler(initial,full90.MAIN_SEED)
    truth=initial.copy()
    queries=0
    for i,row in enumerate(full90.updates(),1):
        q=()
        if i%8==0:
            mode=schedules.phase_name('mixed16',full90.MAIN_SEED,queries)
            q=sampler.draw(mode)
            queries+=1
        yield replay.Row(row.b,row.txi,row.i,row.tx,'lookup',q,row.writes,tuple(truth.get(k,0) for k in q))
        for k,v in row.writes:
            if v:truth[k]=v
            else:del truth[k]
    assert queries==17302 and i==138419 and len(truth)==326989


def run(task):
    window,seed,rep=task
    if window=='72h':
        initial,original=replay.inputs()
        rows=schedules.make_matched_schedule(initial,original,'mixed16',seed)
    else:
        initial=full90.initial()
        rows=long_schedule(initial)
    t=replay.NOW()
    st=auth.State(initial)
    build=replay.NOW()-t
    sessions={}
    allocated={}
    for n,(family,p,handler) in ARMS.items():
        t=replay.NOW()
        if n=='dual':
            dual=Dual()
            sessions[n]=(dual.page,dual.run)
        else:
            c=read_rich.factory(family,p); server=replay.NodeMemo(True)
            sessions[n]=(c,partial(handler,client=c,**({'server_memo':server} if handler in (replay.execute,rival.execute_ref,rival.execute_deflate) else {'memo':server})))
        allocated[n]=replay.NOW()-t

    period_rows={}
    phases={}
    history={}
    query_counts=Counter()
    digest=sha256()
    order=list(sessions)
    steps=0
    n=0
    peak_history=0
    for i,row in enumerate(rows):
        period=1+(row.b-(replay.FIRST if window=='72h' else full90.FIRST))//(43200 if window=='72h' else 30*43200)
        assert 1<=period<=3
        group=period_rows.setdefault(period,{name:Counter() for name in order})
        if row.q:
            digest.update(row.version()+replay.U16.pack(len(row.q))+b''.join(row.q))
            ph=schedules.phase_name('mixed16',seed,n)
            pgroup=phases.setdefault(ph,{name:Counter() for name in order})
            for name in replay.round_robin(order,n+rep):
                cli,handler=sessions[name]
                data=handler(row,state=st,history=history)
                peak=data.pop('peak_cache_B')
                data.pop('cache_B')
                assert peak<=replay.LIMIT
                data.update(calls=1,keys=len(row.q))
                group[name].update(data)
                pgroup[name].update(request_B=data['request_B'],reply_B=data['reply_B'],calls=1,keys=len(row.q),
                                    retries=data.get('retries',0),routing_B=data.get('routing_B',0))
                group[name]['peak_B']=max(group[name]['peak_B'],peak)
            query_counts[ph]+=1
            n+=1
        if row.writes:
            t=replay.NOW()
            for p in {k[0] for k,_ in row.writes}:
                root=st.shard_root(p)
                if any(c.roots[p]==root for c,_ in sessions.values()):
                    history[p,root]=st.page(p)
            st.update(row.writes)
            steps+=1
            if steps%512==0:
                live={(p,a) for c,_ in sessions.values() for p,a in enumerate(c.roots) if a is not None}
                history={k:raw for k,raw in history.items() if k in live}
            update=replay.NOW()-t
            peak_history=max(peak_history,len(history))
            for ctr in group.values():
                ctr.update(update_ns=update,versions=1,key_writes=len(row.writes))
            if window=='90d' and steps%10000==0:
                print(window,steps,n,flush=True)
    assert (n,steps)==((2012,290) if window=='72h' else (17302,138419))
    summed=[]
    for period,stats in sorted(period_rows.items()):
        for name,values in stats.items():
            setup=allocated[name] if period==1 else 0
            init=build if period==1 else 0
            online=values['client_ns']+values['server_ns']
            summed.append(dict(window=window,seed=seed,rep=rep,period=period,strategy=name,bytes=values['request_B']+values['reply_B'],
                query_ns=online,total_ns=online+setup+init+values['update_ns'],setup_ns=setup,index_init_ns=init,
                input_sha256=digest.hexdigest(),peak_history_pages=peak_history,**values))
    phs=[dict(window=window,seed=seed,rep=rep,phase=ph,strategy=name,**v) for ph,stats in phases.items() for name,v in stats.items()]
    print(window,seed,rep,dict(query_counts),flush=True)
    return summed,phs


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('window',choices=['72h','90d'])
    parser.add_argument('--workers',type=int,default=2)
    args=parser.parse_args()
    if args.window=='90d':
        data=[run(('90d',full90.MAIN_SEED,0))]
    else:
        tasks=[('72h',s,rep) for s in full_grid.SEEDS for rep in range(3)]
        with ProcessPoolExecutor(args.workers) as pool:
            data=list(pool.map(run,tasks))
    bench.write_csv(OUT/f'mixed-{args.window}.csv',[r for a,b in data for r in a])
    bench.write_csv(OUT/f'mixed-{args.window}-phases.csv',[r for a,b in data for r in b])

if __name__=='__main__':
    main()
