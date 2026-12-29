"""Replay native JMT with symmetric cache resets. Run from repo root after data normalization."""
from pathlib import Path
from subprocess import run
import csv
import gzip
import hashlib
import io
import shutil
import statistics
import json
from collections import defaultdict

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
WORK = ROOT/'work/cache-lifetime'
SRC = ROOT/'screening/native_jmt'
BUILD = WORK/'jmt-build'
ANCHOR = 112034650
PERIODS = (0, 1, 3, 7)
KEYS = ('queries','key_reads','write_groups','answer_digest','root_digest','initial_root','final_root')

def write(path, rows):
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=rows[0]); w.writeheader(); w.writerows(rows)

def main():
    tsv = WORK/'inputs.tsv'
    (BUILD/'src').mkdir(exist_ok=True, parents=True)
    for f in ('Cargo.toml','Cargo.lock','src/main.rs','src/transport.rs'):
        shutil.copy(SRC/f,BUILD/f)
    with (OUT/'jmt-reset.patch').open() as patch:
        run(['patch','-p1','--quiet'],cwd=BUILD,stdin=patch,check=True)
    run(['cargo','build','--locked','--offline','--release'],cwd=BUILD,check=True)
    run(['cargo','test','--locked','--offline','--release','-q'],cwd=BUILD,check=True)
    reads={}; wires={}; yearly=[]; daily=[]; counts={}
    digest=hashlib.sha256()
    with tsv.open() as src:
        for line in src:
            if line.startswith('Q\t'):
                _,p,_,_,kv=line.rstrip().split('\t')
                pairs=kv.split(',')
                digest.update(bytes.fromhex(p)+bytes([len(pairs)]))
                for pair in pairs:
                    k,v=pair.split('=')
                    digest.update(bytes.fromhex(k)+int(v).to_bytes(8,'big'))
    manifest=json.loads((OUT/'data-manifest.json').read_text())
    assert manifest['block_start']==ANCHOR and manifest['blocks_per_day']==43200
    assert hashlib.sha256(tsv.read_bytes()).hexdigest()==manifest['input_sha256']
    assert digest.hexdigest()==manifest['read_answers_sha256']
    for rep in range(3):
        for period in PERIODS[rep:]+PERIODS[:rep]:
            # Rotate order to reduce warm-up and clock-drift bias.
            wirelog=WORK/'jmt-query.csv'
            command=[BUILD/'target/release/proofcache-native-jmt',tsv,'farcaster','caller','cache','1048576',
                     str(ANCHOR),str(period*43200),wirelog,'rows']
            output=run(command,check=True,capture_output=True,text=True)
            r,=csv.DictReader(io.StringIO(output.stdout))
            assert r['answer_digest']==digest.hexdigest()
            comparable=tuple(r[k] for k in KEYS)
            if not reads: reads[0]=comparable
            assert comparable==reads[0] and int(r['peak_client_B'])<=1048576
            assert int(r['bytes'])==int(r['request_B'])+int(r['reply_B'])
            yearly.append(dict(period_days=period,rep=rep,**r))
            daycat=defaultdict(lambda:[0,0,0,0]); sig=hashlib.sha256()
            with wirelog.open() as f:
                for row in csv.DictReader(f):
                    k=(int(row['day']),row['category'])
                    sums=daycat[k]
                    req,reply,cpu=[int(row[x]) for x in ('request_B','reply_B','query_cpu_ns')]
                    sig.update(req.to_bytes(4,'big')+reply.to_bytes(4,'big'))
                    for i,x in enumerate((1,req,reply,cpu)): sums[i]+=x
            if rep==0:
                wires[period]=sig.digest()
                with wirelog.open('rb') as src,gzip.GzipFile(str(OUT/f'jmt-queries-{period}d.csv.gz'),'wb',mtime=0) as dst: shutil.copyfileobj(src,dst)
            assert wires[period]==sig.digest()
            assert {day for day,category in daycat}==set(range(30))
            assert int(r['queries'])==manifest['queries'] and int(r['write_groups'])==manifest['write_groups']
            assert sum(v[0] for v in daycat.values())==int(r['queries'])
            assert sum(v[1]+v[2] for v in daycat.values())==int(r['bytes'])
            assert sum(v[3] for v in daycat.values())==sum(int(r[k]) for k in ('server_ns','client_ns','session_setup_ns'))
            if not counts: counts={k:v[0] for k,v in daycat.items()}
            assert counts=={k:v[0] for k,v in daycat.items()}
            for (day,category),(n,req,reply,cpu) in sorted(daycat.items()):
                daily.append(dict(period_days=period,rep=rep,day=day,category=category,queries=n,request_B=req,reply_B=reply,query_cpu_ns=cpu))
            write(OUT/'jmt-runs.csv',yearly); write(OUT/'jmt-daily.csv',daily)
            print('JMT',period,rep,r['queries'],r['bytes'],flush=True)
    summaries=[]
    for period in PERIODS:
        rs=[r for r in yearly if r['period_days']==period]
        for subset in ('all','switch','repeat','first','multi-transition'):
            total=[]
            for i in range(3):
                group=[r for r in daily if r['period_days']==period and r['rep']==i and (subset=='all' or r['category']==subset)]
                total.append(tuple(sum(r[k] for r in group) for k in ('queries','request_B','reply_B','query_cpu_ns')))
            n,req,reply,_=total[0]
            summaries.append(dict(period_days=period,scope=subset,queries=n,request_B=req,reply_B=reply,bytes=req+reply,median_query_cpu_ns=statistics.median(t[3] for t in total),median_total_cpu_ns=statistics.median(int(r['total_ns']) for r in rs) if subset=='all' else ''))
    write(OUT/'jmt-summary.csv',summaries)

if __name__=='__main__': main()
