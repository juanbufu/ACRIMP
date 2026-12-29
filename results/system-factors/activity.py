"""Join the fixed workload to verified per-query traffic, without resampling or changing queries."""
import csv
import gzip
from collections import Counter
from pathlib import Path

D=Path(__file__).resolve().parent
L=D.parent/'cache-lifetime'
ARMS=('proofcache','cmp-router','miller-both-side','pickle-demand','jmt','compact-deep','compact-leaf','compact-frontier')

def tags():
    seq=[]; writes=0; prev={}
    with (D.parents[1]/'work/cache-lifetime/inputs.tsv').open() as f:
        for line in f:
            if line.startswith('W\t'): writes+=1
            elif line.startswith('Q\t'):
                _,pos,caller,_,values=line.rstrip().split('\t')
                keys=tuple(x.split('=')[0] for x in values.split(','))
                last=prev.get(caller)
                gap=writes-last[1] if last else None
                bucket=('first' if gap is None else '0' if gap==0 else '1' if gap==1 else '2-9' if gap<10 else '10+')
                switch=last and len(last[0])==len(keys)==1 and last[0]!=keys
                seq.append((int(pos[:8],16),bucket,bool(switch)))
                prev[caller]=(keys,writes)
    assert len(seq)==66513 and writes==15290 and sum(x[2] for x in seq)==35654
    return seq

def main():
    seq=tags(); results=[]
    for period in (0,1,3,7):
        for arm in ARMS:
            path=(L/f'jmt-queries-{period}d.csv.gz' if arm=='jmt' else L/'outputs'/f'{arm}-{period}d-queries.csv.gz')
            count,amount=Counter(),Counter()
            with gzip.open(path,'rt') as f:
                for (b,k,s),row in zip(seq,csv.DictReader(f),strict=True):
                    assert b==int(row['block']) and s==((row.get('type') or row['category'])=='switch')
                    for g in (('all','switch') if s else ('all',)):
                        count[g,k]+=1
                        amount[g,k]+=int(row['request_B'])+int(row['reply_B'])
            for (g,k),n in count.items():
                results.append((period,arm,g,k,n,amount[g,k]))
    with (D/'activity.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(('clear_days','arm','scope','writes_since_previous_query','queries','traffic_B'));w.writerows(results)
    with (L/'analysis-comparison.csv').open() as f:
        for row in csv.DictReader(f):
            totals=[r for r in results if r[:3]==(int(row['period_days']),row['method_id'],row['scope'])]
            assert sum(x[-1] for x in totals)==int(row['traffic_B'])
if __name__=='__main__': main()
