"""Verify both arms' ledgers against the independent fault schedule and aggregate."""
import csv
import gzip
import json
import statistics
import struct
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'outputs'
ARMS=('proofcache','cmp-router')
CELLS=[('none',0)]+[(k,p) for p in (1000,100) for k in ('client','server','drop')]

def save(path,rows):
    with path.open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0]); writer.writeheader(); writer.writerows(rows)

rows=[]; errors=[]; comparisons=[]; base={}; roots=set()
for kind,p in CELLS:
    pair=[]
    schedules=[]
    for arm in ARMS:
        tag=f'{arm}-{kind}-{p}'
        reps=[json.loads((OUT/f'{tag}-r{i}.json').read_text()) for i in range(3)]
        shared={k:v for k,v in reps[0].items() if not (k.endswith('_ns') or k=='rep')}
        assert all({k:q[k] for k in shared}==shared for q in reps)
        z=reps[0]; roots.add((z['roots_answers_sha256'],z['final_root']))
        cnt=Counter(); digest=sha256(); scheduled=set(); warm=0
        with (gzip.open(OUT/f'{tag}.csv.gz','rt') as f,
              gzip.open(ROOT.parent/'cache-lifetime'/'outputs'/f'{arm}-1d-queries.csv.gz','rt') as orig):
            for i,(r,old) in enumerate(zip(csv.DictReader(f),csv.DictReader(orig),strict=True),1):
                assert int(r['seq'])==i==int(old['seq'])
                cold=int(old['cold']); warm+=1-cold
                inj=bool(p and not cold and warm%p==0)
                assert int(r['injected'])==inj
                if inj: scheduled.add(i)
                keys=('first_req','first_reply','retry_req','retry_reply')
                sizes=[int(r[n]) for n in keys]
                digest.update(struct.pack('>4I',*sizes))
                assert min(sizes[:2])>0
                assert (0 not in sizes[2:])==(r['outcome']!='ok')
                if r['outcome']=='ok': assert sizes[2:]==[0,0]
                if r['outcome']=='server_reject': assert sizes[1]==1
                if r['outcome']=='timeout': assert kind=='drop' and inj
                for k,v in zip(keys,sizes,strict=True): cnt[k]+=v
                cnt[r['outcome']]+=1; cnt['queries']+=1
                if inj and r['outcome']=='ok': cnt['injected_accepted_first']+=1
                if not inj and r['outcome']!='ok': cnt['delayed_reject']+=1
                if inj or r['outcome']!='ok':
                    errors.append(dict(arm=arm,kind=kind,period=p,seq=i,caller=old['caller'],day=old['day'],injected=int(inj),outcome=r['outcome'],**dict(zip(keys,sizes))))
        assert cnt['queries']==z['queries']==66513 and len(scheduled)==z['injected']
        assert cnt['client_reject']==z['client_reject'] and cnt['server_reject']==z['server_reject'] and cnt['timeout']==z['timeout']
        assert all(cnt[k]==z[k] for k in keys)
        assert z['wire_sha256']==digest.hexdigest() and z['wrong_accept']==0 and z['recoveries']==z['extra_rounds']==z['queries']-cnt['ok']
        assert z['request_reset_B']==z['recoveries'] and z['reply_nack_B']==z['server_reject']
        assert z['writes']==15290 and z['peak_client_B']<=1048576
        if kind=='none': base[arm]=z['total_B']
        schedules.append(scheduled); pair.append(reps)
        times=[q['total_ns']/1e9 for q in reps]
        rows.append(dict(arm=arm,kind=kind,period=p,queries=z['queries'],warm_eligible=warm,injected=z['injected'],
                         injected_accepted_first=cnt['injected_accepted_first'],delayed_reject=cnt['delayed_reject'],
                         client_reject=z['client_reject'],server_reject=z['server_reject'],timeout=z['timeout'],wrong_accept=z['wrong_accept'],
                         recoveries=z['recoveries'],extra_rounds=z['extra_rounds'],first_request_B=z['first_req'],first_reply_B=z['first_reply'],
                         retry_request_B=z['retry_req'],retry_reply_B=z['retry_reply'],nack_in_first_reply_B=z['reply_nack_B'],
                         reset_in_retry_request_B=z['request_reset_B'],traffic_B=z['total_B'],excess_vs_clean_B=z['total_B']-base[arm],
                         combined_cpu_median_s=statistics.median(times),combined_cpu_min_s=min(times),combined_cpu_max_s=max(times)))
    assert schedules[0]==schedules[1]
    a,c=pair; A=a[0]['total_B']; C=c[0]['total_B']; ds=[(x['total_ns']-y['total_ns'])/1e9 for x,y in zip(a,c,strict=True)]
    comparisons.append(dict(kind=kind,period=p,injected_each=len(schedules[0]),acrimp_B=A,compact_B=C,acrimp_saved_B=C-A,
                            acrimp_saved_pct=round(100*(C-A)/C,6),acrimp_extra_rounds=a[0]['extra_rounds'],compact_extra_rounds=c[0]['extra_rounds'],
                            paired_combined_cpu_delta_median_s=statistics.median(ds),paired_combined_cpu_delta_min_s=min(ds),
                            paired_combined_cpu_delta_max_s=max(ds)))
assert len(roots)==1 and base=={'proofcache':20932667,'cmp-router':21415157}
save(ROOT/'arm-summary.csv',rows); save(ROOT/'comparison.csv',comparisons)
save(ROOT/'fault-events.csv',errors)
print('PASS:', len(comparisons),'conditions, 14 verified per-query ledgers, 42 monthly replays, digest/truth/capacity/clean/fault controls')
