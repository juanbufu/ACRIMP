import concurrent.futures as cf
import json
import subprocess
from pathlib import Path
from evidence import HERE, TOKEN, SIGNATURES, HI
from lifecycle import quantity
def key(r):
    return (r['address'].lower(),quantity(r['blockNumber']),quantity(r['transactionIndex']),
            quantity(r['logIndex']),r['transactionHash'],tuple(r['topics']),r['data'])
URLS=['https://eth-mainnet.g.alchemy.com/v2/demo','https://rpc.mevblocker.io','https://eth.api.pocket.network']
DIR=HERE/'mainnet-ranges';DIR.mkdir(exist_ok=True)
def scan(span):
    lo,hi=span;p=DIR/f'{lo}-{hi}.json'
    if p.exists():return json.loads(p.read_text())
    pocket=HERE/'rpc-chunks'/f'{lo}-{hi}.json'
    if pocket.exists():
        return dict(source='https://eth.api.pocket.network',rows=json.loads(pocket.read_text()))
    params=[{'address':TOKEN,'fromBlock':hex(lo),'toBlock':hex(hi),'topics':[SIGNATURES]}]
    cmd=['curl','-sSL','--max-time','25','-H','content-type: application/json','-d',json.dumps(dict(jsonrpc='2.0',method='eth_getLogs',params=params,id=1))]
    for url in URLS:
        s=subprocess.run(cmd+[url],capture_output=True,text=True)
        try:res=json.loads(s.stdout)
        except ValueError:continue
        rows=res.get('result')
        if isinstance(rows,list) and len(rows)<1000:
            out=dict(source=url,rows=rows);p.write_text(json.dumps(out));return out
    if hi-lo<1000:raise RuntimeError((lo,hi))
    mid=(lo+hi)//2; left=scan((lo,mid));right=scan((mid+1,hi))
    out=dict(source='split',rows=left['rows']+right['rows']);p.write_text(json.dumps(out));return out
if __name__=='__main__':
    spans=[(lo,min(lo+99999,HI)) for lo in range(6000000,HI+1,100000)]
    with cf.ThreadPoolExecutor(8) as pool:ranges=list(pool.map(scan,spans))
    seen=[r for rg in ranges for r in rg['rows']]
    reference=[r for i in (0,1,2) for r in json.loads((HERE/f'0-{i}.json').read_text())['result'] if quantity(r['blockNumber'])<=HI]
    canonical={key(r):r for r in seen}
    reported={key(r):r for r in reference}
    assert len(canonical)==len(seen) and set(reported)<=set(canonical)
    missing=[canonical[k] for k in sorted(set(canonical)-set(reported))]
    checks=[]
    for row in missing:
        tx=row['transactionHash']
        for url in ['https://eth.drpc.org','https://eth-mainnet.public.blastapi.io']:
            from evidence import rpc
            receipt=rpc(url,'eth_getTransactionReceipt',[tx])
            assert receipt['status']=='0x1' and key(row) in {key(r) for r in receipt['logs']}
            checks.append(dict(source=url,tx=tx,blockhash=receipt['blockHash'],address='0x'+row['topics'][1][-40:]))
    (HERE/'canonical-events.json').write_text(json.dumps(sorted(seen,key=key))+'\n')
    (HERE/'explorer-omissions.json').write_text(json.dumps(dict(omitted=missing,verified_receipts=checks),indent=2)+'\n')
    out=dict(from_block=spans[0][0],to_block=HI,screened=spans[-1][1]-spans[0][0]+1,
        spans=len(spans), chain_total=len(seen), routescan_match=len(reported), omissions=len(missing), sources=sorted(set(r['source'] for r in ranges)),
        events=[sum(r['topics'][0]==s for r in seen) for s in SIGNATURES])
    (HERE/'log-audit.json').write_text(json.dumps(out,indent=2)+'\n');print(out)
