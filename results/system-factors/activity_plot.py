"""Fixed bin composition and net traffic effect (all switch queries)."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
D=Path(__file__).resolve().parent
with (D/'activity.csv').open() as f:
    v={(r['arm'],r['writes_since_previous_query'],int(r['clear_days'])):(int(r['queries']),int(r['traffic_B'])) for r in csv.DictReader(f) if r['scope']=='switch'}
bins=['0','1','2-9','10+']
fig,(a,b)=plt.subplots(1,2,figsize=(10.5,4.0),layout='constrained')
x=list(range(4))
n=[v['proofcache',k,0][0] for k in bins];a.bar(x,n,color='#416d80')
for xx,y in zip(x,n):a.text(xx,y+400,f'{y:,}',ha='center',fontsize=9)
a.set(title='How often these gaps occurred',ylabel='Address-switch queries',ylim=(0,max(n)*1.14))
for t,c,off in [(0,'#205b67',-.16),(1,'#df8d37',.16)]:
    y=[100*(1-v['proofcache',k,t][1]/v['cmp-router',k,t][1]) for k in bins]
    b.bar([xx+off for xx in x],y,width=.3,color=c,label='Capacity only' if not t else 'Clear daily')
b.axhline(0,color='#34414a',lw=.8);b.legend(frameon=False)
b.set(title='ACRIMP vs cached compact proof',ylabel='Traffic saved (%)')
for ax in (a,b):
    ax.set_xticks(x,bins);ax.set_xlabel('Registry write groups since previous query by same caller')
    ax.spines[['top','right']].set_visible(False)
fig.savefig(D/'activity.png',dpi=160)
