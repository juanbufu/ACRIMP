"""Capture an exhaustive SQD transaction/log census plus independent mainnet RPC checks."""
import gzip
import json
import subprocess
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

HERE = Path(__file__).resolve().parent
SQD = 'https://portal.sqd.dev/datasets/ethereum-mainnet/stream'
RPC = 'https://rpc.mevblocker.io'
DISPERSE = '0xd152f549545093347a162dce210e7293f1452150'
USDC = '0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48'
METHOD = '0xc73a2d60'
TRANSFER = '0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
SIGS = [json.loads((HERE.parent/'mixed-access/rpc/usdc'/f'0-{i}.json').read_text())['result'][0]['topics'][0] for i in range(3)]
FIRST = 24136053
START, END = 1767225600, 1767484800

def fetch(url,payload):
    for attempt in range(4):
        r = subprocess.run(['curl','-fsSL','--compressed','--max-time','45','-H','Content-Type: application/json','-d',json.dumps(payload),url],capture_output=True)
        if r.returncode == 0: return r.stdout
        time.sleep(1+attempt)
    raise RuntimeError((url,r.stderr[:300]))

def rpc(method,params):
    r = json.loads(fetch(RPC,dict(jsonrpc='2.0',id=1,method=method,params=params)))
    return r['result']

def header(b):
    r=rpc('eth_getBlockByNumber',[hex(b),False])
    return dict(number=int(r['number'],16),hash=r['hash'],timestamp=int(r['timestamp'],16),parentHash=r['parentHash'])

def save(path,data):
    path.write_bytes(gzip.compress(json.dumps(data,separators=(',',':')).encode(),mtime=0))

def capture(bounds):
    lo,hi = bounds
    path=HERE/f'segment-{lo}-{hi}.json.gz'
    if path.is_file():return
    req=dict(type='evm',toBlock=hi,fields=dict(block=dict(number=True,hash=True,timestamp=True),
        transaction={k:True for k in ('transactionIndex','hash','from','to','input','status')},
        log={k:True for k in ('transactionIndex','logIndex','topics','address','data')}),
        transactions=[dict(to=[DISPERSE],sighash=[METHOD],logs=True)],
        logs=[dict(address=[USDC],topic0=SIGS),
              dict(address=[USDC],topic0=[TRANSFER],topic2=['0x'+DISPERSE[2:].zfill(64)],transaction=True)])
    blocks=[]
    while lo<=hi:
        data=fetch(SQD,{**req,'fromBlock':lo})
        segment=[json.loads(line) for line in data.splitlines()]
        if 'header' not in segment[-1]: raise ValueError(data[:300])
        ns=[x['header']['number'] for x in segment]
        assert ns==sorted(set(ns)) and lo<=ns[0]<=ns[-1]<=hi
        blocks.extend(segment)
        lo=ns[-1]+1
    assert blocks[-1]['header']['number']==hi
    save(path,blocks)

def main():
    dest=HERE/'bounds.json'
    if not dest.exists():
        left,right=FIRST+21000,FIRST+21601
        assert header(left)['timestamp']<END<=header(right)['timestamp']
        while left+1<right:
            mid=(left+right)//2
            if header(mid)['timestamp']<END:left=mid
            else:right=mid
        heads=list(map(header,[FIRST-1,FIRST,right-1,right]))
        for a,b,t in ((heads[0],heads[1],START),(heads[2],heads[3],END)):
            assert a['timestamp']<t<=b['timestamp'] and a['hash']==b['parentHash']
        dest.write_text(json.dumps(heads,indent=2)+'\n')
    last=json.loads(dest.read_text())[-2]['number']
    spans=[(lo,min(lo+1799,last)) for lo in range(FIRST,last+1,1800)]
    with ThreadPoolExecutor(3) as p:list(p.map(capture,spans))
    print('complete',FIRST,last,len(spans))

if __name__=='__main__': main()
