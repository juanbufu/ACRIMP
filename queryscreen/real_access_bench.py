"""Replay observed non-Hop queries; alternate implementation order, not access weights."""
import gzip
import json
import random
import time
from datetime import datetime, timezone

from queryscreen import adaptive_bench as bench
from queryscreen.adaptive_rule import METHODS, choose
from queryscreen.adaptive_sticky import choose_sticky
from queryscreen.adaptive_threshold import choose_threshold
from queryscreen.adaptive_roster import measure_roster
from queryscreen.bootstrap import ROOT

RAW=ROOT/'data/raw/real-access'
OUT=ROOT/'results/real-access'
WORK=ROOT/'work/real-access/eth'


def sql_rows(db,sql,params):
    cur=db.execute(sql,params)
    while batch:=cur.fetchmany(8192):
        for block,ts,bh,tx,pos,token,sender,receiver,data in batch:
            yield dict(chain_id=1,block_number=block,timestamp=ts,block_hash=bh,transaction_hash=tx,
                       log_index=pos,token_address=token,**{'from':sender},to=receiver,value=str(int(data,16)))


def ci_source(rec):
    import duckdb
    db=duckdb.connect()
    db.execute('set threads=2')
    files=[str(WORK/(datetime.fromtimestamp(t,timezone.utc).date().isoformat()+'.stable.parquet'))
           for t in (rec['start_ts'],rec['end_ts'])]
    tokens=[t.lower() for t in rec['token_addresses']]
    keys=[k.lower() for k in rec['recipients']]
    sql='select * from read_parquet(?) where token in (select unnest(?)) and block between ? and ?'
    params=[files,tokens,rec['from_block'],rec['to_block']]
    source=bench.build_source(sql_rows(db,sql,params))
    gold_rows=sql_rows(db,sql+' and receiver in (select unnest(?))',params+[keys])
    query=bench.prepare_query(gold_rows,keys,str(rec['source_commit']))
    edges=db.execute('''select count(*) from read_parquet(?) where token in (select unnest(?))
        and receiver in (select unnest(?)) and (abs(ts-?)<=300 or abs(ts-?)<=300)''',
        [files,tokens,keys,rec['start_ts'],rec['end_ts']]).fetchone()[0]
    db.close()
    source.context['bounds']=[rec['from_block'],rec['to_block']]
    return source,query,edges


def aml_source(rec):
    b,e=rec['from_block'],rec['to_block']
    f=RAW/'aml-events'/f"{rec.get('raw_lo',b)}-{rec.get('raw_hi',e)}.jsonl.gz"
    with gzip.open(f,'rt') as stream: rows=[json.loads(line) for line in stream]
    if 'raw_lo' in rec:
        rows=[r for r in rows if b<=r['block_number']<=e]
    assert all(b<=r['block_number']<=e for r in rows)
    source=bench.build_source(rows)
    source.context.pop('tokens')
    source.context.update(bounds=[b,e],asset_filter='all canonical ERC20 Transfer events')
    query=bench.prepare_query(rows,rec['addresses'],str(rec['sha']))
    return source,query,None


def observed_menu(policy,n,q,prior):
    if policy=='history':
        return choose(n,q,methods=METHODS) if prior else choose_sticky(n,q,None)
    if policy=='threshold':
        return choose_threshold(n,q,None,512)
    return policy


def benchmark(app,rec,prior):
    source,query,edges=(aml_source if app.startswith('aml') else ci_source)(rec)
    n,q=len(source.keys),len(query.keys)
    policies=[*METHODS,'history','threshold']
    actions={p:observed_menu(p,n,q,prior) for p in policies}
    planner={}
    for p in policies:
        start=time.process_time_ns()
        for _ in range(200): observed_menu(p,n,q,prior)
        planner[p]=(time.process_time_ns()-start)/200e6 if p in ('threshold','history') else 0
    # Share the actual kernel timing when policies choose the exact same operation.
    # Records remain paired; repeated CPU measurements do not increase access counts.
    runs={m:[] for m in METHODS}
    for rep in range(5):
        order=list(METHODS)
        random.Random(f"{rec['from_block']}/{rep}").shuffle(order)
        for m in order:
            built=bench.build_method(source,m)
            met,_=measure_roster(source,built,query,cached=False,old=None,mode='full')
            runs[m].append((built.setup_ms,met))
    rows=[]
    for p,m in actions.items():
        for rep,(setup,met) in enumerate(runs[m]):
            online=setup+met['server_ms']+met['client_ms']+planner[p]
            rows.append(dict(app=app,receipt=rec.get('comment_id',rec.get('sha')),lo=rec['from_block'],hi=rec['to_block'],
                n=n,q=q,rows=len(query.gold),edge_hits=edges,policy=p,method=m,repeat=rep,
                wire=met['total_bytes'],directory=met['directory_bytes'],proof=met['proof_bytes'],data=met['bucket_bytes'],
                source_ms=source.setup_ms,roster_ms=query.setup_ms,plan_ms=planner[p],directory_ms=setup,
                serve_ms=met['server_ms'],verify_ms=met['client_ms'],online_ms=online,total_ms=source.setup_ms+query.setup_ms+online))
    print(app,rec['from_block'],n,q,len(query.gold),actions['history'],actions['threshold'],'verified',flush=True)
    return rows
