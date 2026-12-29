"""Download complete Ethereum Transfer-topic windows and compare two public RPC endpoints."""
import concurrent.futures as cf
import gzip
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
WORK=ROOT/'work/real-access-aml-events'
SIG='0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
ENDPOINTS=('https://eth.drpc.org/','https://rpc.mevblocker.io/')
FIELDS=('blockNumber','blockHash','transactionHash','transactionIndex','logIndex','address','topics','data')

def logs(ep,lo,hi,used):
    data=json.dumps(dict(jsonrpc='2.0',id=1,method='eth_getLogs',params=[dict(fromBlock=hex(lo),toBlock=hex(hi),topics=[SIG])]))
    options=[ep] if ep==ENDPOINTS[0] else [ep,'https://eth.api.pocket.network/','https://ethereum-mainnet.gateway.tatum.io/','https://eth-mainnet.public.blastapi.io/']
    if hi-lo>9 and ep!=ENDPOINTS[0]:
        mid=(lo+hi)//2
        return logs(ep,lo,mid,used)+logs(ep,mid+1,hi,used)
    for target in options*2:
        try:
            raw=subprocess.check_output(['curl','-fsS','--compressed','--max-time','15','-H','Content-Type: application/json','-d',data,target],stderr=subprocess.DEVNULL)
            res=json.loads(raw)
            if not isinstance(res.get('result'),list):
                if hi>lo and '10000' in str(res.get('error')):
                    mid=(lo+hi)//2
                    return logs(ep,lo,mid,used)+logs(ep,mid+1,hi,used)
                raise ValueError(str(res.get('error')))
            used.add(target)
            return res['result']
        except (subprocess.CalledProcessError,ValueError):continue
    if hi-lo>1:
        mid=(lo+hi)//2
        return logs(ep,lo,mid,used)+logs(ep,mid+1,hi,used)
    raise RuntimeError((ep,lo,hi))

def content(r):
    assert not r.get('removed',False)
    return (int(r['blockNumber'],16),int(r['logIndex'],16),r['blockHash'].lower(),r['transactionHash'].lower(),int(r['transactionIndex'],16),r['address'].lower(),tuple(t.lower() for t in r['topics']),r['data'].lower())

def fetch(lo,hi):
    p=WORK/f'{lo}-{hi}.jsonl.gz';meta=WORK/f'{lo}-{hi}.json'
    if meta.exists() and p.exists():return
    used=set()
    with cf.ThreadPoolExecutor(2) as pool:
        a,b=[f.result() for f in [pool.submit(logs,ep,lo,hi,used) for ep in ENDPOINTS]]
    aa=sorted(map(content,a));bb=sorted(map(content,b))
    if aa!=bb:
        raise ValueError(f'endpoint mismatch {lo}-{hi}: {len(aa)} vs {len(bb)}')
    assert len({(r[0],r[1]) for r in aa})==len(aa)
    assert all(lo<=r[0]<=hi and r[6][0]==SIG for r in aa)
    ts={int(r['blockNumber'],16):int(r['blockTimestamp'],16) for r in a+b if r.get('blockTimestamp')}
    out=[];dig=hashlib.sha256()
    for blk,idx,bh,tx,ti,contract,topics,value in aa:
        if len(topics)!=3 or not all(re.fullmatch('0x0{24}[a-f0-9]{40}',t) for t in topics[1:]) or not re.fullmatch('0x[a-f0-9]{64}',value):continue
        row=dict(chain_id=1,block_number=blk,timestamp=ts[blk],block_hash=bh,transaction_hash=tx,log_index=idx,token_address=contract,value=str(int(value,16)),**{'from':'0x'+topics[1][-40:], 'to':'0x'+topics[2][-40:]})
        line=(json.dumps(row,separators=(',',':'))+'\n').encode();dig.update(line);out.append(line)
    with gzip.GzipFile(p,'wb',compresslevel=1,mtime=0) as f:f.writelines(out)
    meta.write_text(json.dumps(dict(lo=lo,hi=hi,endpoints=sorted(used),all_transfer=len(aa),canonical=len(out),normalized_sha256=dig.hexdigest())))
    
def run():
    import sys
    manifest=HERE.parent/'aml-roaster'/(sys.argv[1] if len(sys.argv)>1 else 'benchmark.jsonl')
    items=list(map(json.loads,manifest.read_text().splitlines()))
    ranges=[(r['from_block'],r['to_block']) for r in items if r.get('from_block') and r.get('fully_scanned')==r.get('attempted')]
    if manifest.name=='history.jsonl':
        ranges=[]
        for r in items:
            bounds={(q['from_block'],q['to_block']) for q in r.get('queries',[])}
            if r['status'] in ('advanced_cursor','reported_attempts'):
                ranges.extend((lo,hi) for lo,hi in sorted(bounds) if hi-lo==199)
    if any(r.get('fetch_from') for r in items):
        ranges=[(r['fetch_from'],r['fetch_to']) for r in sorted(items,key=lambda r:r['possibilities'])]
    WORK.mkdir(exist_ok=True,parents=True)
    groups={rg:[(i,min(i+19,rg[1])) for i in range(rg[0],rg[1]+1,20)] for rg in ranges}
    errors=[]
    with cf.ThreadPoolExecutor(5) as pool:
        jobs={pool.submit(fetch,*chunk):chunk for chunks in groups.values() for chunk in chunks}
        for f in cf.as_completed(jobs):
            try:f.result()
            except Exception as e:errors.append(str(e));print(str(e)[:320],flush=True)
            assemble(groups)
    if errors:raise RuntimeError(errors[:3])

def assemble(groups):
    for (a,b),chunks in groups.items():
        out=HERE/f'{a}-{b}.jsonl.gz';md=HERE/f'{a}-{b}.json'
        if md.exists() and out.exists():continue
        if not all((WORK/f'{x}-{y}.json').is_file() for x,y in chunks):continue
        desc=[json.loads((WORK/f'{x}-{y}.json').read_text()) for x,y in chunks]
        tmp=out.with_suffix('.partial')
        with tmp.open('wb') as f2:
            for x,y in chunks:f2.write((WORK/f'{x}-{y}.jsonl.gz').read_bytes())
        tmp.replace(out)
        meta=dict(from_block=a,to_block=b,endpoints=sorted({ep for r in desc for ep in r.get("endpoints", ENDPOINTS)}),all_transfer=sum(x['all_transfer'] for x in desc),canonical=sum(x['canonical'] for x in desc),compressed_sha256=hashlib.sha256(out.read_bytes()).hexdigest(),parts=desc)
        md.write_text(json.dumps(meta,indent=2));print(a,b,meta['canonical'],'verified',flush=True)


if __name__=='__main__':run()
