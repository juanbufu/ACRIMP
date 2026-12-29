"""All 72 hours, exact full totals for every baseline and partial variant."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import csv
from functools import partial as bind
from itertools import product
from statistics import median
from unittest.mock import patch

from screening.daily_binding import replay
from . import bench, partial, policies, read_rich, schedules, sparse_check

OUT = replay.ROOT / 'results/binding-full'
SEEDS = (100003, 100019, 100043)
PARTIAL = {'partial_points': ('partial_points', policies.NEVER),
           'partial_q8': ('partial_q', 8), 'partial_q32': ('partial_q', 32)}
CONFIGS = {**read_rich.GRID, **PARTIAL}
KEY_CELL = ('q32-s8-r75', 8)


def factory(family, param):
    if family.startswith('partial_'):
        return sparse_check.PartialClient('points' if family=='partial_points' else 'q_threshold', param)
    return read_rich.factory(family, param)


def initialize():
    global INITIAL, ORIGINAL
    INITIAL, ORIGINAL = replay.inputs()
    assert len(INITIAL)==193791 and len(ORIGINAL)==2012
    assert sum(bool(r.writes) for r in ORIGINAL)==290


def run_one(task):
    case, seed, cadence, rep = task
    rows = ORIGINAL if case=='natural' else schedules.make_schedule(INITIAL, ORIGINAL, case, seed, cadence)
    assert [(r.version(),r.writes) for r in rows if r.writes]==[(r.version(),r.writes) for r in ORIGINAL if r.writes]
    with patch.object(policies, 'make_client', factory), patch.object(replay, 'execute', sparse_check.execute):
        metrics, _, _ = bench.one(INITIAL, rows, CONFIGS, rep)
    for m in metrics:
        assert int(m['versions'])==290 and m['peak_cache_B']<=replay.LIMIT
        assert m['bytes']==m['request_B']+m['reply_B']
        assert m['calls']==sum(bool(r.q) for r in rows)
        assert m['keys']==sum(len(r.q) for r in rows)
        m.update(workload=case,seed=seed,cadence=cadence,query_ns=m['client_ns']+m['server_ns']-m['setup_ns'])
    return metrics


def modern_one(task):
    from . import omit, rival
    case, seed, cadence, rep = task
    rows = schedules.make_schedule(INITIAL, ORIGINAL, case, seed, cadence)
    methods = {'mirror_ref': ('points',policies.NEVER,rival.execute_ref),
               'mirror_zlib': ('points',policies.NEVER,rival.execute_deflate),
               'omit_points': ('points',policies.NEVER,omit.execute),
               'omit_q8': ('q_threshold',8,omit.execute),
               'omit_page': ('incremental',1,bind(omit.execute,reuse=False))}
    def owner(name,param):
        family, threshold, handler = methods[name]
        client = read_rich.factory(family, threshold)
        client.handler = handler
        return client
    def dispatch(row,client,*args):
        return client.handler(row,client,*args)
    configs={n:(n,threshold) for n,(_,threshold,_) in methods.items()}
    with patch.object(policies,'make_client',owner), patch.object(replay,'execute',dispatch):
        metrics,_,_ = bench.one(INITIAL,rows,configs,rep)
    for m in metrics:
        assert m['versions']==290 and m['writes']==306
        assert m['calls']==290//cadence and m['peak_cache_B']<=replay.LIMIT
        m.update(workload=case,seed=seed,cadence=cadence,query_ns=m['client_ns']+m['server_ns']-m['setup_ns'])
    return metrics


def summarize(data):
    by_case = defaultdict(list)
    for r in data:
        by_case[r['workload'],int(r['cadence']),int(r['seed'])].append(r)
    table=[]
    for (case,cadence,seed), rows in sorted(by_case.items()):
        first = {r['strategy']:r for r in rows if int(r['rep'])==0}
        assert set(first)==set(CONFIGS)
        for r in rows:
            assert int(first[r['strategy']]['bytes'])==int(r['bytes'])
        best=min(int(first[s]['bytes']) for s in read_rich.GRID)
        rivals=[s for s in read_rich.GRID if int(first[s]['bytes'])==best]
        def median_cpu(strategy):
            return median(int(r['total_ns']) for r in rows if r['strategy']==strategy)
        ref=min(rivals,key=median_cpu)
        reps=sorted({int(r['rep']) for r in rows})
        flat={(r['strategy'],int(r['rep'])):r for r in rows}
        for p in PARTIAL:
            b=int(first[p]['bytes'])
            def pct(metric):
                return median(100*(int(flat[p,i][metric])/int(flat[ref,i][metric])-1) for i in reps)
            table.append(dict(workload=case,cadence=cadence,seed=seed,strategy=p,calls=first[p]['calls'],
                keys=first[p]['keys'],baseline_best_B=best,baseline_min_cpu_winner=ref,n_ties=len(rivals),candidate_B=b,
                saved_B=best-b,saved_pct=100*(1-b/best),partial_offers=first[p].get('partial_offers') or 0,
                root_mismatches=first[p].get('root_mismatches') or 0,reused_keys=first[p].get('reused_keys') or 0,
                reps=len(reps),paired_total_cpu_pct=pct('total_ns'),paired_query_cpu_pct=pct('query_ns')))
    return table


def tasks():
    key, cad = KEY_CELL
    primary=[('natural',0,0,i) for i in range(5)]
    primary.extend((key,s,cad,i) for s in SEEDS for i in range(5))
    others=[(k,s,c,0) for k,s,c in product(schedules.MATRIX,SEEDS,[1,8]) if (k,c)!=KEY_CELL]
    # Launch the longest global dispersal cells early to limit the pool tail.
    others.sort(key=lambda t:(-schedules.MATRIX[t[0]][0],t[2], 'global' not in t[0]))
    return primary, others


def run_jobs(jobs, workers, name, handler=run_one):
    data=[]
    with ProcessPoolExecutor(workers,initializer=initialize) as pool:
        futures=[pool.submit(handler,t) for t in jobs]
        for i,future in enumerate(as_completed(futures),1):
            data.extend(future.result())
            if i%10==0 or i==len(jobs):
                print(name,i,len(jobs),flush=True)
    data.sort(key=lambda r:(r['workload'],r['cadence'],r['seed'],r['rep'],r['strategy']))
    bench.write_csv(OUT/name,data)
    return data


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--stage',choices=['key','grid','modern','summarize','all'],default='all')
    parser.add_argument('--workers',type=int,default=4)
    args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    primary,others=tasks()
    if args.stage in ('all','key'):
        result=run_jobs(primary,args.workers,'grid-key.csv')
        bench.write_csv(OUT/'grid-key-comparisons.csv',summarize(result))
    if args.stage in ('all','grid'):
        run_jobs(others,args.workers,'grid-cells.csv')
    if args.stage in ('all','modern'):
        extension=[t for t in primary if t[0]!='natural']+others
        run_jobs(extension,args.workers,'grid-modern.csv',modern_one)
    if args.stage in ('all','summarize'):
        data=[]
        for name in ['grid-key.csv','grid-cells.csv']:
            with (OUT/name).open() as f:
                data.extend(csv.DictReader(f))
        assert len(data)==len(CONFIGS)*(len(primary)+len(others))
        table=summarize(data)
        assert len(table)==(48*len(SEEDS)+1)*len(PARTIAL)
        bench.write_csv(OUT/'grid-comparisons.csv',table)
        for name in PARTIAL:
            print(name,Counter((r['saved_B']>0)-(r['saved_B']<0) for r in table if r['strategy']==name and r['workload']!='natural'))


if __name__=='__main__':
    main()
