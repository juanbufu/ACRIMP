"""Cross-check every event label; summarize real requests/replies and paired CPU."""
import csv
import gzip
import json
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from statistics import median

D = Path(__file__).resolve().parent
ARMS = ('kim-ancestor', 'kim-ancestor-side')
SCOPES = {'all': 66513, 'switch': 35654, 'service': 33784, 'service-switch': 3590}
CALLER = '00000000fc700472606ed4fa22623acf62c60553'
IDENTITY = ('seq', 'block', 'caller', 'type', 'day', 'cold')
REF = D.parent/'cache-lifetime/outputs/compact-frontier-1d-queries.csv.gz'


def get_counters(paths):
    with ExitStack() as scope:
        readers = [csv.DictReader(scope.enter_context(gzip.open(p,'rt'))) for p in paths]
        counters = [{k: Counter() for k in SCOPES} for arm in ARMS]
        for triple in zip(*readers, strict=True):
            ref = triple[0]
            for row, arm in zip(triple[1:], counters, strict=True):
                assert all(row[k] == ref[k] for k in IDENTITY)
                subs = ['all']
                if ref['type'] == 'switch':
                    subs.append('switch')
                if ref['caller'] == CALLER:
                    subs.append('service')
                    if ref['type'] == 'switch':
                        subs.append('service-switch')
                for k in subs:
                    arm[k].update(queries=1, request_B=int(row['request_B']),reply_B=int(row['reply_B']),cpu_ns=int(row['query_cpu_ns']))
    return counters


def export(name, rows):
    with (D/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def wire_balance(folder):
    groups = {k: Counter() for k in SCOPES}
    with ExitStack() as stack:
        readers = [csv.DictReader(stack.enter_context(gzip.open(folder / f'{a}-1d-queries.csv.gz', 'rt'))) for a in ARMS]
        for a,b in zip(*readers,strict=True):
            diff = sum(int(a[x])-int(b[x]) for x in ('request_B','reply_B'))
            switch,svc = a['type']=='switch',a['caller']==CALLER
            for k in ['all'] + (['switch'] if switch else []) + (['service'] if svc else []) + (['service-switch'] if svc and switch else []):
                groups[k].update(fewer_queries=int(diff>0),equal_queries=int(diff==0),more_queries=int(diff<0),
                                 gross_saved_B=max(0,diff),gross_extra_B=max(0,-diff),net_saved_B=diff)
    return [dict(scope=k,**v) for k,v in groups.items()]


pairs = []
hashes = {a:set() for a in ARMS}
for rep in range(3):
    folder = D/'outputs'/f'pair-{rep+1}'
    runs = [json.loads((folder/f'{a}.json').read_text()) for a in ARMS]
    cs = get_counters([REF]+[folder/f'{a}-1d-queries.csv.gz' for a in ARMS])
    for arm,c,r in zip(ARMS,cs,runs,strict=True):
        hashes[arm].add(r['wire_sha256'])
        assert r['rep']==rep and r['arm']==arm and r['full']==0 and r['peak_B']<=1048576
        for subset in ('all','switch'):
            for k in ('queries','request_B','reply_B'):
                assert c[subset][k]==r['stats'][subset][k]
            assert c[subset]['cpu_ns']==r['stats'][subset]['query_ns']
        c['all']['cpu_ns']=r['total_ns']
    for k,n in SCOPES.items():
        a,b=(c[k] for c in cs)
        assert a['queries']==b['queries']==n
        abytes=a['request_B']+a['reply_B']
        bbytes=b['request_B']+b['reply_B']
        pairs.append(dict(pair=rep+1,scope=k,queries=n,ancestor_request_B=a['request_B'],
            ancestor_reply_B=a['reply_B'],ancestor_total_B=abytes,side_request_B=b['request_B'],
            side_reply_B=b['reply_B'],side_total_B=bbytes,saved_B=abytes-bbytes,saved_pct=100*(abytes-bbytes)/abytes,
            ancestor_cpu_s=a['cpu_ns']/1e9,side_cpu_s=b['cpu_ns']/1e9,paired_delta_cpu_s=(b['cpu_ns']-a['cpu_ns'])/1e9))
assert all(len(i)==1 for i in hashes.values())
export('paired-runs.csv',pairs)
summary=[]
for scope in SCOPES:
    rows=[r for r in pairs if r['scope']==scope]
    row={k:v for k,v in rows[0].items() if k not in ('pair','ancestor_cpu_s','side_cpu_s','paired_delta_cpu_s')}
    for f in ('ancestor_cpu_s','side_cpu_s','paired_delta_cpu_s'):
        row['median_'+f]=median(r[f] for r in rows)
    row['min_paired_delta_cpu_s']=min(r['paired_delta_cpu_s'] for r in rows)
    row['max_paired_delta_cpu_s']=max(r['paired_delta_cpu_s'] for r in rows)
    summary.append(row)
export('summary.csv',summary)
balance=wire_balance(D/'outputs/pair-1')
for x,y in zip(balance,summary,strict=True):
    assert x['scope']==y['scope'] and x['net_saved_B']==y['saved_B']
export('wire-balance.csv',balance)
