"""Join experiment outputs after every measured repetition has finished; no inference from partial runs."""
from pathlib import Path
from collections import defaultdict
from statistics import median
import csv, json
D=Path(__file__).resolve().parent
PERIOD=(0,7,3,1)
NAMES={'proofcache':'ProofCache 完整系统','cmp-router':'带缓存紧凑证明','miller-both-side':'强化 Miller 移植','pickle-demand':'按需 PICKLE 移植','jmt':'原生 JMT＋缓存','compact-deep':'选层（内层）','compact-leaf':'强简单叶','compact-frontier':'固定位置'}
CAPS=('all','switch')
def rd(name):
    with (D/name).open() as f: return list(csv.DictReader(f))
def write(name,rows):
    with (D/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]); w.writeheader(); w.writerows(rows)
def gain(a,b): return (b-a)*100/b
def row(t,a,g,b,c,n,r,d):
    return dict(period_days=t,method_id=a,method=NAMES[a],scope=g,traffic_B=b,cpu_s=c*1e-9,queries=n,rep=r,day=d)
def main():
    runs=[]; days=[]; roots=set(); wire=defaultdict(set)
    jmt_daily=rd('jmt-daily.csv'); jmt_runs=rd('jmt-runs.csv')
    for t in PERIOD:
        for r in range(3):
            for a in NAMES:
                if a=='jmt':
                    lines=[x for x in jmt_daily if (int(x['period_days']),int(x['rep']))==(t,r)]
                    run,=[x for x in jmt_runs if (int(x['period_days']),int(x['rep']))==(t,r)]
                else:
                    run=json.loads((D/'outputs'/f'{a}-{t}d-r{r}.json').read_text())
                    assert int(run['peak_B'])<=1048576 and int(run['purges'])==(29//t if t else 0)
                    roots.add(run['roots_answers_sha256']); wire[t,a].add(run['wire_sha256'])
                for g in CAPS:
                    dd=[]
                    for d in range(30):
                        if a=='jmt':
                            xs=[x for x in lines if int(x['day'])==d and (g=='all' or x['category']==g)]
                            n,b,c=(sum(int(x[k]) for x in xs) for k in ('queries','request_B','query_cpu_ns'))
                            b+=sum(int(x['reply_B']) for x in xs)
                        else:
                            x=run['stats'].get(f'day{d:02}'+('' if g=='all' else '-switch'),{})
                            n,b,c=x.get('queries',0),x.get('request_B',0)+x.get('reply_B',0),x.get('query_ns',0)
                        dd.append((b,c,n))
                        if r==0: days.append((t,a,g,d,b,n))
                    b,c,n=map(sum,zip(*dd))
                    if g=='all': c=int(run['total_ns'])
                    assert n=={'all':66513,'switch':35654}[g]
                    runs.append(row(t,a,g,b,c,n,r,-1))
    assert len(roots)==1 and all(len(v)==1 for v in wire.values())
    grouped={(t,a,g):[x for x in runs if (x['period_days'],x['method_id'],x['scope'])==(t,a,g)] for t in PERIOD for a in NAMES for g in CAPS}
    sums=[]; pairs=[]; weeks=[]
    for (t,a,g),xs in grouped.items():
        assert len(xs)==3 and len({x['traffic_B'] for x in xs})==1
        v=xs[0].copy(); del v['rep'],v['day']
        v['cpu_s']=round(median(x['cpu_s'] for x in xs),6)
        sums.append(v)
        if a in ('proofcache','compact-deep'): continue
        m='compact-deep' if a in ('compact-leaf','compact-frontier') else 'proofcache'
        ys=grouped[t,m,g]; base=xs[0]['traffic_B']; ours=ys[0]['traffic_B']
        cpus=[y['cpu_s']-x['cpu_s'] for x,y in zip(xs,ys,strict=True)]
        pairs.append(dict(period_days=t,scope=g,ours=NAMES[m],baseline=NAMES[a],queries=xs[0]['queries'],ours_B=ours,baseline_B=base,saved_B=base-ours,
                          saved_pct=round(gain(ours,base),5),ours_cpu_s=round(median(y['cpu_s'] for y in ys),6),base_cpu_s=v['cpu_s'],
                          extra_cpu_s=round(median(cpus),6),min_extra_cpu_s=round(min(cpus),6),max_extra_cpu_s=round(max(cpus),6)))
        for w in range(5):
            bb,ob=(sum(b for tt,aa,gg,d,b,n in days if tt==t and aa==method and gg==g and d//7==w) for method in (a,m))
            weeks.append(dict(period_days=t,scope=g,from_day=w*7,to_day=min(30,(w+1)*7)-1,ours=NAMES[m],baseline=NAMES[a],ours_B=ob,baseline_B=bb,saved_B=bb-ob,saved_pct=round(gain(ob,bb),5)))
    write('analysis-comparison.csv',sums);write('analysis-pairs.csv',pairs);write('analysis-weeks.csv',weeks)
    return sums,pairs,weeks
if __name__=='__main__': main()
