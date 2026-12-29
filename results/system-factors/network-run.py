"""Replay matched real packet lengths over controlled TCP; never infer production latency."""
import csv, gzip, random, statistics, sys
from pathlib import Path
from collections import defaultdict
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parents[1]))
from screening.binding_workloads.transport_probe import measure
A=('proofcache','cmp-router','miller-both-side','pickle-demand','jmt','compact-deep','compact-leaf','compact-frontier')
L=(('loopback',0,0),('1Mbps-4ms',1,4),('10Mbps-4ms',10,4),('10Mbps-30ms',10,30))
n,size=66513,64
rng=random.Random(20261110)
ids=[1+rng.randrange(j*n//size,(j+1)*n//size) for j in range(size)]
where=set(ids)
P=D.parent/'cache-lifetime'
def write(name,fields,rows):
    with (D/name).open('w',newline='') as f:
        w=csv.writer(f);w.writerow(fields);w.writerows(rows)
def load():
    pairs={}
    for period in (0,1):
        exact={}
        for arm in A:
            path=P/f'jmt-queries-{period}d.csv.gz' if arm=='jmt' else P/'outputs'/f'{arm}-{period}d-queries.csv.gz'
            total=0
            with gzip.open(path,'rt') as f:
                for i,row in enumerate(csv.DictReader(f),1):
                    assert int(row.get('seq') or row['ordinal'])==i
                    if i in where:
                        pos=int(row['block'])
                        assert exact.setdefault(i,pos)==pos
                        a,b=int(row['request_B']),int(row['reply_B'])
                        pairs[i,(period,arm)]=b'q'*a,b'r'*b
                    total+=int(row['request_B'])+int(row['reply_B'])
            assert i==n
            summaries=list(csv.DictReader((P/'analysis-comparison.csv').open()))
            s,=[r for r in summaries if r['method_id']==arm and int(r['period_days'])==period and r['scope']=='all']
            assert total==int(s['traffic_B'])
    assert len(pairs)==size*2*len(A)
    return pairs
def jobs(pairs,rep):
    arms=[(period,arm) for arm in A for period in (0,1)]
    for j,i in enumerate(ids):
        k=(j+3*rep)%len(arms);order=arms[k:]+arms[:k]
        if (j+rep)%2: order.reverse()
        for arm in order: yield i,arm,*pairs[i,arm]
        if j%16==0:
            for b in (1,4096): yield i,(-1,f'cal-{b}'),b'q',b'r'*b
def run():
    pairs=load()
    rows=[]
    for rep in range(3):
        for link,rate,rtt in L[rep:]+L[:rep]:
            def log(i,arm,req,reply,ns):
                rows.append((rep,link,i,*arm,len(req),len(reply),ns))
            measure(list(jobs(pairs,rep)),rate,rtt,log)
            print(rep,link,len(rows),flush=True)
    write('network-observations.csv',('rep','link','ordinal','period_days','arm','request_B','reply_B','transport_ns'),rows)
def summary():
    grouped=defaultdict(list)
    with (D/'network-observations.csv').open() as f:
        for r in csv.DictReader(f):
            grouped[r['link'],int(r['period_days']),r['arm'],int(r['rep'])].append((int(r['ordinal']),int(r['request_B'])+int(r['reply_B']),int(r['transport_ns'])/1e6))
    rows=[]; paired=[]; cal=[]
    for link,_,_ in L:
        for period in (0,1):
            for arm in A:
                means=[];p95s=[];diff=[]
                for rep in range(3):
                    v=grouped[link,period,arm,rep]
                    ref=grouped[link,period,'proofcache',rep]
                    assert [x[0] for x in v]==[x[0] for x in ref]==ids
                    means.append(statistics.mean(x[2] for x in v));p95s.append(sorted(x[2] for x in v)[60])
                    diff.append(statistics.mean(y[2]-x[2] for x,y in zip(v,ref)))
                rows.append([link,period,arm,size,sum(x[1] for x in v),statistics.median(means),statistics.median(p95s),*means])
                paired.append([link,period,arm,statistics.median(diff),min(diff),max(diff),*diff])
        for b in (1,4096):
            vals=[x[2] for r in range(3) for x in grouped[link,-1,f'cal-{b}',r]]
            assert len(vals)==12
            cal.append([link,1,b,len(vals),statistics.median(vals)])
    write('network-summary.csv',('link','period_days','arm','n_per_round','sample_B','median_mean_ms','median_p95_ms','mean0_ms','mean1_ms','mean2_ms'),rows)
    write('network-paired.csv',('link','period_days','baseline','ours_minus_baseline_ms','min_ms','max_ms','rep0_ms','rep1_ms','rep2_ms'),paired)
    write('network-calibration.csv',('link','request_B','reply_B','n','median_ms'),cal)
if __name__=='__main__': run();summary()
