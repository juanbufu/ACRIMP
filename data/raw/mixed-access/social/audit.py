from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import collections
import gzip
import json
import subprocess

from replay import HERE, REGISTRY, decode, read_calls
URL='https://mainnet.optimism.io'

def rpc(method,params):
    payload=json.dumps(dict(id=1,jsonrpc='2.0',method=method,params=params))
    cmd=['curl','-fsSL','--compressed','--retry','3','--max-time','40','-H','Content-Type: application/json','--data',payload,URL]
    return json.loads(subprocess.check_output(cmd))

def get_chunk(bounds):
    lo,hi=bounds
    name=HERE/'events'/f'{lo}-{hi}.json.gz'
    if name.exists():
        return json.loads(gzip.decompress(name.read_bytes()))
    r=rpc('eth_getLogs',[dict(address=REGISTRY,fromBlock=hex(lo),toBlock=hex(hi))])
    if 'result' not in r:
        if hi==lo:raise RuntimeError(r)
        mid=(lo+hi)//2
        return get_chunk((lo,mid))+get_chunk((mid+1,hi))
    rows=[[int(x['blockNumber'],16), int(x['logIndex'],16), x['transactionHash'],x['topics'], x['data']] for x in r['result']]
    assert all(lo<=x[0]<=hi for x in rows)
    name.write_bytes(gzip.compress(json.dumps(rows,separators=(',',':')).encode(),compresslevel=3,mtime=0))
    return rows

def run():
    calls=read_calls()
    start=int(calls[0]['blockNumber'])
    end=int(calls[-1]['blockNumber'])
    deploy=int(json.loads((HERE/'creation-receipt.json').read_text())['blockNumber'],16)
    (HERE/'events').mkdir(exist_ok=True)
    blocks=list(range(deploy,start,4500))+list(range(start,end+1,36))+[end+1]
    spans=[(a,b-1) for a,b in zip(blocks,blocks[1:])]
    with ThreadPoolExecutor(5) as pool: rows=[r for group in pool.map(get_chunk,spans) for r in group]
    assert len(rows)==len({(r[0],r[1]) for r in rows}) and rows==sorted(rows, key=lambda r:(r[0],r[1]))
    txs={r['hash'] for r in calls}
    pre=[r for r in rows if r[2] not in txs]
    print('other topics',collections.Counter(r[3][0] for r in pre),flush=True)
    assert all(r[0]<start for r in pre)
    matched=collections.defaultdict(list)
    for b,li,tx,topics,dat in rows:
        if tx in txs: matched[tx].append((topics[0],int(topics[2],16),bytes.fromhex(topics[1][26:])))
    sig='0xf2e19a901b0748d8b08e428d0468896a039ac751ec4fec49b44b7b9c28097e45'  # Keccak256(Register(address,uint256,address))
    assert not any(r[3][0]==sig for r in pre)
    for call in calls:
        assert matched[call['hash']]==[(sig,fid,key) for fid,key in decode(call)]
    report=dict(chain_id=10,registry=REGISTRY,first_block=deploy,last_block=end,register_sig=sig,
                calls=len(calls),register_logs=sum(map(len,matched.values())),other_prelaunch_logs=len(pre),
                other_prelaunch_topics=dict(collections.Counter(r[3][0] for r in pre)),other_logs_during_run=0)
    (HERE/'rpc-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report,flush=True)
if __name__=='__main__':run()
