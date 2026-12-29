"""Produce machine-readable paired CPU and observed retained-footprint comparisons."""
import csv, json, statistics as stats
from pathlib import Path
OUT=Path(__file__).resolve().parent
arms=('proofcache','cmp-router')
get=lambda arm,tag:json.loads((OUT/f'{arm}-{tag}.json').read_text())
rows=[(get(arms[0],i),get(arms[1],i)) for i in range(3)]
fields=['server_query_ns','build_ns','update_ns','server_setup_ns','server_ns','client_query_ns','mixed_reset_ns','mac_combined_process_peak_RSS_B']
def dump(name, rows):
    with (OUT/name).open('w') as f:
        w=csv.DictWriter(f,rows[0]);w.writeheader();w.writerows(rows)
out=[]
for f in fields:
    a,b=zip(*[(p[f],c[f]) for p,c in rows]); ds=[x-y for x,y in zip(a,b)]
    out.append(dict(metric=f,acrimp_median=stats.median(a),compact_median=stats.median(b),paired_delta_median=stats.median(ds),paired_delta_min=min(ds),paired_delta_max=max(ds)))
dump('cpu-summary.csv',out)
mem=[get(a,'retained') for a in arms]
out=[]
for f in ('caller_days','p50_session_peak_B','p95_session_peak_B','max_session_peak_B','mirrors_peak','active_peak','shared_peak','combined_peak'):
    a,b=(m[f] for m in mem)
    out.append(dict(metric=f,acrimp=a,compact=b,delta=a-b))
dump('memory-summary.csv',out)
