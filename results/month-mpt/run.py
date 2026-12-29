"""Run with the pinned MPT venv, from any directory. No network or new trace."""
import csv
import gzip
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
from pathlib import Path
from time import process_time_ns as now

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
WORK = ROOT / 'work/month-mpt'
sys.path[:0] = [str(ROOT), str(ROOT / 'results/native-iavl')]
import run as shared
from screening.binding_workloads import rival_mpt as m, fresh72_replay
M = shared.META
SRC = Path(m.__file__)
shared.WORK = WORK


def save(name, result):
    (OUT/name).write_text(json.dumps(result, indent=2)+'\n')


def native(rep):
    m.selfcheck()
    mapping, events = fresh72_replay.load_trace(shared.INPUT)
    assert len(mapping)==M['initial_members']
    t=now();tree=m.bulk(mapping); build=now()-t
    initial=tree.root_hash.hex(); epoch=0; clients={}; nodes=purges=reads=key_reads=present=writes=key_writes=peak=calls=warm=0
    update=setup=reset=query=0; req=reply=0
    answers=hashlib.sha256();roots=hashlib.sha256();edit_roots=hashlib.sha256()
    with (WORK/'queries.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(('index','position','day','request_B','reply_B','query_cpu_ns','new_nodes'))
        for row,who,changes in events:
            if changes:
                t=now()
                for k,v in changes:
                    if v: tree.set(k, m.integer(v))
                    else: tree.delete(k)
                update+=now()-t;writes+=1;key_writes+=len(changes)
                edit_roots.update(tree.root_hash)
                continue
            day=(row.b-M['block_start'])//M['blocks_per_day']
            if day!=epoch:
                assert day==epoch+1
                t=now();clients.clear();reset+=now()-t;epoch=day;purges+=1
            if who not in clients:
                t=now();clients[who]=(m.Cache(),m.Cache(True));setup+=now()-t
                size=sum(sys.getsizeof(v) for v in vars(clients[who][0]).values())+8192
                assert size<=m.r.LIMIT;peak=max(peak,size);calls+=1
            t=now(); stats=m.exchange(row,tree,*clients[who]);elapsed=now()-t
            query+=elapsed;reads+=1;key_reads+=len(row.q);a,b=stats['request_B'],stats['reply_B']
            assert a==14+20*len(row.q) and b>=78
            req+=a;reply+=b;nodes+=stats['nodes'];warm+=stats['nodes']==0
            p=row.version();answers.update(p+bytes([len(row.q)]));roots.update(p+tree.root_hash)
            for k,v in zip(row.q,row.truth,strict=True):
                answers.update(k+v.to_bytes(8,'big'));present+=v!=0
            w.writerow((reads,p.hex(),day,a,b,elapsed,stats['nodes']))
    assert (reads,key_reads,writes,purges,answers.hexdigest())==(M['queries'],M['key_reads'],M['write_groups'],29,M['read_answers_sha256'])
    assert key_writes==M['key_writes']
    ra,rb,wire=shared.audit_wire(WORK/'queries.csv',True);assert (ra,rb)==(req,reply)
    if rep==0:
        with (WORK/'queries.csv').open('rb') as src, gzip.GzipFile(str(OUT/'mpt-queries.csv.gz'),'wb',mtime=0) as dst: shutil.copyfileobj(src,dst)
    save(f'mpt-r{rep}.json',dict(queries=reads,key_reads=key_reads,present=present,absent=key_reads-present,write_groups=writes,key_writes_including_transient=key_writes,request_B=req,reply_B=reply,bytes=req+reply,peak_client_B=peak,session_setups=calls,daily_purges=purges,new_nodes=nodes,zero_new_node_queries=warm,build_ns=build,update_ns=update,setup_ns=setup,reset_ns=reset,query_ns=query,total_ns=build+update+setup+reset+query,initial_root=initial,final_root=tree.root_hash.hex(),root_digest=roots.hexdigest(),write_roots_sha256=edit_roots.hexdigest(),answer_digest=answers.hexdigest(),wire_sha256=wire))
    print('MPT',rep,req,reply,req+reply,flush=True)


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    assert importlib.metadata.version('trie')=='3.1.0' and shared.sha(shared.INPUT)==M['input_sha256']
    archive=json.loads((shared.BASE/'outputs/proofcache-1d-r0.json').read_text())
    rows=[];deltas=[];ref=None
    env=dict(os.environ,PYTHONPATH=str(ROOT),PYTHONHASHSEED='0')
    for rep, order in enumerate([('mpt','crimp'),('crimp','mpt'),('mpt','crimp')]):
        costs={}
        for index,arm in enumerate(order,1):
            print(f'rep={rep} arm={arm}',flush=True)
            subprocess.run([sys.executable,__file__,arm,str(rep)],cwd=ROOT,check=True,env=env)
            if arm=='mpt':
                d=json.loads((OUT/f'mpt-r{rep}.json').read_text())
                signature=tuple(v for k,v in d.items() if not k.endswith('_ns'))
                if ref is None:ref=signature
                assert signature==ref
                a,b,peak=d['request_B'],d['reply_B'],d['peak_client_B'];qry=d['query_ns']
            else:
                d=json.loads((WORK/f'proofcache-1d-r{rep}.json').read_text())
                assert all(d[k]==archive[k] for k in ('root','roots_answers_sha256','wire_sha256','peak_B','full','purges','writes'))
                s=d['stats']['all'];a,b,peak=s['request_B'],s['reply_B'],d['peak_B'];qry=s['query_ns']
                assert (a,b)==(archive['stats']['all']['request_B'],archive['stats']['all']['reply_B'])
                if rep==0: assert shared.audit_wire(WORK/'proofcache-1d-queries.csv.gz',False)==(a,b,d['wire_sha256'])
                save(f'crimp-r{rep}.json',{**{k:v for k,v in d.items() if k!='stats'},'all':s})
            costs[arm]=d['total_ns'];rows.append(dict(rep=rep,order=index,arm=arm,request_B=a,reply_B=b,total_B=a+b,peak_client_B=peak,query_ns=qry,total_ns=d['total_ns']))
        deltas.append((costs['crimp']-costs['mpt'])/1e9)
    with (OUT/'runs.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    by={k:[r for r in rows if r['arm']==k] for k in ('mpt','crimp')};c=by['crimp'][0]['total_B'];n=by['mpt'][0]['total_B']
    save('summary.json',dict(queries=M['queries'],key_reads=M['key_reads'],write_groups=M['write_groups'],trace_sha256=M['input_sha256'],answers_sha256=M['read_answers_sha256'],crimp_B=c,mpt_B=n,saved_B=n-c,saved_percent=100*(n-c)/n,cpu_deltas_s=deltas,median_paired_cpu_delta_s=statistics.median(deltas),**{k+'_median_cpu_s':statistics.median(x['total_ns'] for x in v)/1e9 for k,v in by.items()},python=sys.version,host=platform.platform(),trie=importlib.metadata.version('trie'),rlp=importlib.metadata.version('rlp'),eth_hash=importlib.metadata.version('eth-hash'),frozen_adapter_sha256=shared.sha(SRC)))
    print((OUT/'summary.json').read_text())


if __name__=='__main__':
    if len(sys.argv)==1:main()
    elif sys.argv[1]=='mpt':native(int(sys.argv[2]))
    elif sys.argv[1]=='crimp':shared.crimp(int(sys.argv[2]))
