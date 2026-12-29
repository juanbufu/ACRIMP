"""Three positive seeds, same topology and CPU accounting, all five protocols."""
from concurrent.futures import ProcessPoolExecutor
from statistics import median
from unittest.mock import patch

from screening.daily_binding import replay
from . import bench, partial, policies, rival, sparse_check

OUT = replay.ROOT / 'results/binding-full'
HANDLERS = {'points': replay.execute, 'partial': partial.execute_partial,
            'mirror': rival.execute_mirror, 'mirror_deflate': rival.execute_deflate,
            'mirror_ref': rival.execute_ref}


def run(seed):
    initial,original = replay.inputs()
    snap = bench.split_state(initial,original)
    rows,_ = bench.schedule_inputs(initial,original,sparse_check.CASE,seed,8,False)
    records = []
    def factory(name,param):
        c = policies.WorkloadClient('points',param)
        c.handler = HANDLERS[name]
        return c
    def dispatch(row,client,*args):
        return client.handler(row,client,*args)
    with patch.object(policies,'make_client',factory),patch.object(replay,'execute',dispatch):
        for i in range(7):
            scores,_,_ = bench.one(snap,rows,{n:(n,65535) for n in HANDLERS},i)
            for r in scores:
                assert r['peak_cache_B'] <= replay.LIMIT
                r.update(seed=seed, query_ns=r['client_ns']+r['server_ns']-r['setup_ns'])
            records.extend(scores)
    return records


def main():
    with ProcessPoolExecutor(3) as pool:
        data = [r for chunk in pool.map(run,sparse_check.SEEDS) for r in chunk]
    OUT.mkdir(parents=True,exist_ok=True)
    bench.write_csv(OUT/'rival-repeats.csv',data)
    pooled = {}
    for label in HANDLERS:
        group = [r for r in data if r['strategy']==label]
        pooled[label] = {
            col: [sum(r[col] for r in group if r['rep']==i) for i in range(7)]
            for col in ['bytes','request_B','reply_B','total_ns','query_ns']}
        assert len(set(pooled[label]['bytes'])) == 1
    summ = []
    for label,cols in pooled.items():
        base = pooled['mirror']
        summ.append(dict(strategy=label,**{c:median(v) for c,v in cols.items()},
                    peak_client_B=max(r['peak_cache_B'] for r in data if r['strategy']==label),
                    paired_total_cpu_vs_mirror_pct=median((a/b-1)*100 for a,b in zip(cols['total_ns'],base['total_ns'])),
                    paired_query_cpu_vs_mirror_pct=median((a/b-1)*100 for a,b in zip(cols['query_ns'],base['query_ns']))))
    bench.write_csv(OUT/'rival-summary.csv',summ)
    for r in summ:
        print(r)

if __name__=='__main__':
    main()
