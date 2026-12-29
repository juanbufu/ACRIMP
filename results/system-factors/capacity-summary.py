"""Join saved repetitions, check selected invariants, write paper-ready matched cells."""
import csv,gzip,hashlib,json,sys
from statistics import median
from pathlib import Path
D=Path(__file__).resolve().parent;ROOT=D.parents[1];BASE=ROOT/'results/cache-lifetime';WORK=ROOT/'work/system-factors/capacity'
sys.path.insert(0,str(BASE));sys.path.insert(0,str(ROOT))
import replay as b

def read(path):
    with path.open() as f:return list(csv.DictReader(f))

def save(name,rows):
    with (D/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)

def jmt_ref(ttl,rep):
    rec,=[x for x in read(BASE/'jmt-runs.csv') if (int(x['period_days']),int(x['rep']))==(ttl,rep)]
    switch=[x for x in read(BASE/'jmt-daily.csv') if (int(x['period_days']),int(x['rep']),x['category'])==(ttl,rep,'switch')]
    h=hashlib.sha256()
    with gzip.open(BASE/f'jmt-queries-{ttl}d.csv.gz','rt') as f:
        for row in csv.DictReader(f):h.update(int(row['request_B']).to_bytes(4,'big')+int(row['reply_B']).to_bytes(4,'big'))
    return dict(native=rec,wire_sha256=h.hexdigest(),switch_B=sum(int(x['request_B'])+int(x['reply_B']) for x in switch),switch_cpu_ns=sum(int(x['query_cpu_ns']) for x in switch))

def main():
    meta=json.loads((BASE/'data-manifest.json').read_text()); summary=[];runs=[];peaks={}
    rows={}; roots={}
    for kib in [256,384,1024,4096]:
        for ttl in (0,1):
            for arm in b.ARMS+('jmt',):
                source='cache-lifetime' if kib==1024 else 'new-replay'
                rs=[]
                for rep in range(3):
                    path=(BASE/'outputs' if kib==1024 else WORK/str(kib))/f'{arm}-{ttl}d-r{rep}.json'
                    z=(jmt_ref(ttl,rep) if arm=='jmt' and kib==1024 else json.loads(path.read_text()))
                    row=dict(capacity_KiB=kib,clear_days=ttl,method=arm,rep=rep,source=source,status=z.get('status','ok'),wire_B='',switch_B='',total_cpu_s='',switch_cpu_s='',peak_or_required_B='',wire_hash='',answer_root_hash='')
                    if row['status']=='infeasible':
                        row['peak_or_required_B']=z['required_B'];assert z['required_B']>kib*1024
                    elif arm=='jmt':
                        j=z['native']
                        assert int(j['queries'])==66513 and int(j['peak_client_B'])<=kib*1024 and j['answer_digest']==meta['read_answers_sha256']
                        row.update(wire_B=int(j['bytes']),switch_B=z['switch_B'],total_cpu_s=int(j['total_ns'])/1e9,switch_cpu_s=z['switch_cpu_ns']/1e9,peak_or_required_B=int(j['peak_client_B']),wire_hash=z['wire_sha256'],answer_root_hash=j['root_digest'])
                    else:
                        s=z['stats']; assert s['all']['queries']==66513 and s['switch']['queries']==35654 and z['writes']==15290 and z['peak_B']<=kib*1024 and z['purges']==(29 if ttl else 0)
                        row.update(wire_B=s['all']['request_B']+s['all']['reply_B'],switch_B=s['switch']['request_B']+s['switch']['reply_B'],total_cpu_s=z['total_ns']/1e9,switch_cpu_s=s['switch']['query_ns']/1e9,peak_or_required_B=z['peak_B'],wire_hash=z['wire_sha256'],answer_root_hash=z['roots_answers_sha256'])
                    rs.append(row);runs.append(row)
                cols=['capacity_KiB','clear_days','method','status','source','wire_B','switch_B','peak_or_required_B','wire_hash','answer_root_hash']
                assert all(len({r[c] for r in rs})==1 for c in cols)
                s={c:rs[0][c] for c in cols}
                for c in ('total_cpu_s','switch_cpu_s'):s[c]=round(median(r[c] for r in rs),6) if s['status']=='ok' else ''
                if s['status']=='ok':
                    group='jmt' if arm=='jmt' else 'common'
                    assert roots.setdefault(group,s['answer_root_hash'])==s['answer_root_hash']
                rows[kib,ttl,arm]=s;summary.append(s)
    for ttl in [0,1]:
        for arm in b.ARMS:
            for kib in [384,4096]:
                s=rows[kib,ttl,arm]
                if s['status']=='ok':assert s['wire_hash']==rows[1024,ttl,arm]['wire_hash']
    save('capacity-runs.csv',runs);save('capacity-summary.csv',summary)
    pairs=[]
    for kib in [256,384,1024,4096]:
        for ttl in [0,1]:
            for arm in ['cmp-router','pickle-demand','miller-both-side','jmt','compact-leaf','compact-frontier']:
                ours='compact-deep' if arm in ('compact-leaf','compact-frontier') else 'proofcache'
                x,y=rows[kib,ttl,ours],rows[kib,ttl,arm]; valid=x['status']==y['status']=='ok'
                row=dict(capacity_KiB=kib,clear_days=ttl,ours=ours,baseline=arm,status='ok' if valid else 'not_comparable',all_saved_pct='',switch_saved_pct='',paired_cpu_delta_s='')
                if valid:
                    for name,col in [('all_saved_pct','wire_B'),('switch_saved_pct','switch_B')]:
                        row[name]=round(100*(1-x[col]/y[col]),6)
                    calc=lambda a:[r['total_cpu_s'] for r in runs if (r['capacity_KiB'],r['clear_days'],r['method'])==(kib,ttl,a)]
                    row['paired_cpu_delta_s']=round(median(i-j for i,j in zip(calc(ours),calc(arm),strict=True)),6)
                pairs.append(row)
    save('capacity-pairs.csv',pairs)
if __name__=='__main__':main()
