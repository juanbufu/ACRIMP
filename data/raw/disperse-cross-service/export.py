"""Validate SQD records against mainnet RPC and export the frozen 72-hour service stream."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
import runpy
import struct
from collect import DISPERSE, FIRST, HERE, METHOD, SIGS, TRANSFER, USDC, rpc, save

def load(path):
    with gzip.open(path,'rt') as f: return json.load(f)

def canonical_logs(lo,hi,topics):
    return rpc('eth_getLogs',[dict(fromBlock=hex(lo),toBlock=hex(hi),address=USDC,topics=topics)])

def main():
    decoder=runpy.run_path(HERE.parent/'mixed-access/batch/acquire.py')['decode']
    bounds=json.loads((HERE/'bounds.json').read_text())
    last=bounds[-2]['number']
    initial=load(HERE.parent/'independent-confirmation/final.json.gz')
    assert set(initial)==set(json.loads((HERE.parent/'mixed-access/rpc/usdc-q4/final.json').read_text()))
    hits,admin,deposits={},[],set()
    by_block={}
    census=Counter(admin_events=0,changed=0)
    prev_span=FIRST-1
    for path in sorted(HERE.glob('segment-*.json.gz')):
        lo,hi=[int(k) for k in path.name.split('.')[0].split('-')[1:]]
        assert lo==prev_span+1
        prev_span=hi
        rows=load(path)
        assert rows[-1]['header']['number']==hi
        for row in rows:
            head=row['header'];b=head['number'];assert lo<=b<=hi and b not in by_block
            by_block[b]=head['hash']
            for log in row.get('logs',[]):
                if log['address']==USDC and log['topics'][0] in SIGS:
                    admin.append((b,log['transactionIndex'],log['logIndex'],head['hash'],*log['topics']))
                if log['address']==USDC and log['topics'][0]==TRANSFER and log['topics'][2][-40:]==DISPERSE[2:]:
                    deposits.add((b,log['transactionIndex'],log['logIndex'],head['hash']))
            for tx in row.get('transactions',[]):
                if tx['to']!=DISPERSE or tx['input'][:10]!=METHOD: continue
                census['all_direct_method']+=1
                decoded=decoder(tx['input'])
                if decoded is None: continue
                assert tx['hash'] not in hits
                hits[tx['hash']]=(b,head['hash'],tx,decoded)
    assert prev_span==last
    raw=HERE/'rpc-checks.json.gz'
    if not raw.exists():
        spans=[(lo,min(lo+1999,last)) for lo in range(FIRST,last+1,2000)]
        def logs(span):
            lo,hi=span
            return dict(lo=lo,hi=hi,admin=canonical_logs(lo,hi,[SIGS]),
                        inflows=canonical_logs(lo,hi,[TRANSFER,None,'0x'+DISPERSE[2:].zfill(64)]))
        with ThreadPoolExecutor(3) as pool:
            chunks=list(pool.map(logs,spans))
            receipts=list(pool.map(lambda h:rpc('eth_getTransactionReceipt',[h]),sorted(hits)))
        save(raw,dict(chunks=chunks,receipts=receipts))
    independent=load(raw)
    admin_rpc=[];deposits_rpc=set()
    lo=FIRST
    for part in independent['chunks']:
        assert part['lo']==lo
        lo=part['hi']+1
        for kind in ('admin','inflows'):
            for log in part[kind]:
                b=int(log['blockNumber'],16);txi=int(log['transactionIndex'],16);i=int(log['logIndex'],16)
                assert part['lo']<=b<=part['hi'] and not log.get('removed') and log['address']==USDC
                pos=(b,txi,i,log['blockHash'])
                if kind=='admin': admin_rpc.append((*pos,*log['topics']))
                else: deposits_rpc.add(pos)
    assert lo==last+1 and sorted(admin)==sorted(admin_rpc) and deposits==deposits_rpc
    events=[]
    for b,txi,i,bh,signature,*args in admin:
        assert signature in SIGS[:2] and len(args)==1 and args[0].startswith('0x'+'0'*24)
        events.append(((b,txi,i),'w','0x'+args[0][-40:],int(signature==SIGS[0])))
    seen=set()
    for receipt in independent['receipts']:
        h=receipt['transactionHash'];assert h not in seen;seen.add(h)
        b,bh,tx,(keys,amounts)=hits[h]
        txi=tx['transactionIndex']
        assert int(receipt['blockNumber'],16)==b and receipt['blockHash']==bh and int(receipt['transactionIndex'],16)==txi
        assert int(receipt['status'],16)==tx['status']==1, 'A qualifying revert requires executed-prefix tracing before export'
        transfers=[('0x'+l['topics'][1][-40:],'0x'+l['topics'][2][-40:],int(l['data'],16)) for l in receipt['logs'] if l['address']==USDC and l['topics'][0]==TRANSFER]
        assert transfers==[(tx['from'],DISPERSE,sum(amounts[:len(keys)]))]+[(DISPERSE,k,v) for k,v in zip(keys,amounts)]
        for i,key in enumerate(keys): events.append(((b,txi,i),'q',key,0))
    assert seen==set(hits)
    assert len({e[0] for e in events})==len(events)
    assert not ({e[0][:2] for e in events if e[1]=='q'} & {e[0][:2] for e in events if e[1]=='w'})
    state=dict(initial); prev=None
    lines=[f'I\t{k[2:]}\t{v}' for k,v in sorted(initial.items())]
    for pos,kind,key,val in sorted(events):
        if kind=='w':
            census['admin_events']+=1
            if val!=state.get(key,0):
                census['changed']+=1
                lines.append(f'W\t{key[2:]}={val}')
            if val: state[key]=val
            else: state.pop(key,None)
        else:
            assert state.get(key,0)==val
            group='first' if prev is None else ('switch' if prev!=key else 'repeat')
            census[group]+=1
            prev=key
            lines.append(f'Q\t{struct.pack(">III",*pos).hex()}\t{DISPERSE[2:]}\t{group}\t{key[2:]}={val}')
    data=('\n'.join(lines)+'\n').encode()
    (HERE/'inputs.tsv').write_bytes(data)
    stats=dict(**census,qualifying_txs=len(hits),failed_txs=0,queries=sum(census[g] for g in ('first','repeat','switch')),
               inflow_logs=len(deposits),distinct_recipients=len({e[2] for e in events if e[1]=='q'}),
               independent_log_spans=len(independent['chunks']),initial_members=len(initial),final_members=len(state),
               start_block=FIRST,end_block=last,key_bytes=20,value_bytes=1,sha256=hashlib.sha256(data).hexdigest())
    (HERE/'audit.json').write_text(json.dumps(stats,indent=2)+'\n')
    print(stats)
if __name__=='__main__':main()
