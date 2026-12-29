"""Recompute byte attribution from individual requests and paired system CPU from runs."""
import csv
import gzip
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from . import bench

OUT = Path(__file__).resolve().parents[2] / 'results/compact-audit'
ARMS = ('paths', 'batch', 'batch-cache-cold', 'batch-cache', 'compact-frontier', 'compact-deep')


def load(name):
    with (OUT / name).open() as src:
        return list(csv.DictReader(src))


def main():
    ledger, systems = [], []
    for name, router in [('farcaster','fresh'), ('earlier-farcaster','farcaster'),
                         ('usdc-caller','caller'), ('usdc-payer','payer')]:
        reps = load(f'{name}-runs.csv')
        sums, counts = Counter(), Counter()
        by_query = defaultdict(dict)
        with gzip.open(OUT / f'{name}-queries.csv.gz','rt') as src:
            for q in csv.DictReader(src):
                if 'arm' in q:
                    pairs = [(q['arm'],int(q['request_B'])+int(q['reply_B']))]
                    seq = int(q['seq0'])
                else:
                    pairs = [(a,int(q[a+'_request_B'])+int(q[a+'_reply_B'])) for a in ARMS]
                    seq = int(q['seq'])
                for arm,v in pairs:
                    sums[arm] += v
                    counts[arm] += 1
                    by_query[seq][arm] = v
                by_query[seq]['keys'] = int(q['keys'])
        assert set(sums)==set(ARMS)
        for q in by_query.values():
            assert len(q)==1+len(ARMS) and (q['keys']!=1 or q['paths']==q['batch'])
        assert sum(q['paths']-q['batch'] for q in by_query.values() if q['keys']>1)==sums['paths']-sums['batch']
        for a in ARMS:
            aa = [r for r in reps if r['arm']==a]
            assert len(aa)==3 and all(int(r['bytes'])==sums[a] and int(r['queries'])==counts[a] for r in aa)
        delta = [sums[a]-sums[b] for a,b in zip(ARMS[:3],ARMS[1:4])]
        assert sum(delta)==sums['paths']-sums['batch-cache']
        ledger.append(dict(workload=name, queries=len(by_query), multi=sum(q['keys']>1 for q in by_query.values()),
                           **{k+'_B':sums[k] for k in ARMS}, cross_key_saved_B=delta[0],
                           cold_format_saved_B=delta[1], cross_query_saved_B=delta[2],
                           cross_query_saved_pct=round(100*delta[2]/sums['batch-cache-cold'],4)))
        rr = load('router-'+router+'.csv')
        cols = {a:sorted((r for r in rr if r['arm']==a),key=lambda r:int(r['rep']))
                for a in ('cmp-router','proofcache')}
        ca, pc = cols.values()
        assert len(ca)==len(pc)==3
        assert all(x['rep']==y['rep'] and x['final_root']==y['final_root']==reps[0]['final_root'] for x,y in zip(ca,pc))
        b1,b2 = int(ca[0]['bytes']),int(pc[0]['bytes'])
        if router in ('farcaster','fresh'):
            assert b1==sums['batch-cache']+len(by_query) and b2==sums['compact-deep']+len(by_query)
        pairs=[(int(y['total_ns'])-int(x['total_ns']))/1e9 for x,y in zip(ca,pc)]
        systems.append(dict(workload=name, cmp_B=b1, proofcache_B=b2, saved_B=b1-b2,
                           saved_pct=round(100*(b1-b2)/b1,4), cpu_delta_s=median(pairs),
                           cpu_delta_min_s=min(pairs),cpu_delta_max_s=max(pairs)))
    bench.write_csv(OUT/'attribution.csv',ledger)
    bench.write_csv(OUT/'system.csv',systems)


if __name__=='__main__':
    main()
