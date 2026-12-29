"""Reconstruct real Disperse-USDC recipient screening; run from any directory."""
import collections
import concurrent.futures as cf
from datetime import date, datetime, time as midnight, timedelta
import gzip
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlencode

OUT = Path(__file__).resolve().parent
WORK = OUT.parents[3] / 'work/mixed-batch'
WORK.mkdir(parents=True,exist_ok=True)
DISPERSE = '0xd152f549545093347a162dce210e7293f1452150'
USDC = '0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48'
METHOD = '0xc73a2d60'
TRANSFER = '0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
FIRST, LAST = 22606143, 23264565
BEGIN, END = date(2025,6,1), date(2025,9,1)
ROUTE = 'https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api'
SCOUT = 'https://eth.blockscout.com/api/v2/advanced-filters'


def fetch(url, payload=None):
    args=['curl','-fsSL','--max-time','50','-A','Mozilla/5.0']
    if payload is not None:
        args += ['-H','Content-Type: application/json','--data-binary',json.dumps(payload)]
    return json.loads(subprocess.check_output([*args,url],stderr=subprocess.DEVNULL))


def save(path, value):
    with gzip.open(path.with_suffix('.tmp'), 'wt') as out:
        json.dump(value, out, separators=(',', ':'))
    path.with_suffix('.tmp').replace(path)


def get(path):
    with gzip.open(path, 'rt') as stream:
        return json.load(stream)


def rpc_chunk(hashes, inputs_only=False):
    methods = ('eth_getTransactionByHash',) if inputs_only else ('eth_getTransactionByHash','eth_getTransactionReceipt')
    ids = [(h,m) for h in hashes for m in methods]
    requests = [dict(id=i, method=m, params=[h], jsonrpc='2.0') for i,(h,m) in enumerate(ids)]
    urls = ['https://eth.drpc.org','https://rpc.mevblocker.io','https://eth.api.pocket.network']
    for i in range(5):
        try:
            response=fetch(urls[i%len(urls)],requests)
            raw={int(r['id']):r['result'] for r in response}
            assert set(raw)==set(range(len(ids))) and all(raw.values())
            for j,h in enumerate(hashes):
                if inputs_only:
                    assert raw[j]['hash']==h
                    save(WORK/(h+'.input.gz'),raw[j])
                else:
                    assert raw[2*j]['hash']==raw[2*j+1]['transactionHash']==h
                    save(WORK/(h+'.json.gz'),[raw[2*j],raw[2*j+1]])
            return
        except (subprocess.SubprocessError,KeyError,TypeError,ValueError,AssertionError):
            time.sleep(i)
    if len(hashes) == 1:
        raise RuntimeError(hashes[0])
    div=len(hashes)//2
    rpc_chunk(hashes[:div],inputs_only)
    rpc_chunk(hashes[div:],inputs_only)


def ensure(hashes, inputs_only=False):
    missing=[h for h in sorted(hashes) if not (WORK/(h+'.json.gz')).is_file()
             and not (inputs_only and (WORK/(h+'.input.gz')).is_file())]
    batch=14 if inputs_only else 4
    with cf.ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda keys:rpc_chunk(keys,inputs_only),
                      [missing[i:i+batch] for i in range(0,len(missing),batch)]))


def inflows():
    path=OUT/'inflow-index.json.gz'
    if path.is_file():
        return get(path)
    q=dict(module='logs',action='getLogs',address=USDC,topic0=TRANSFER,topic2='0x'+DISPERSE[2:].zfill(64),
           topic0_2_opr='and',fromBlock=FIRST,toBlock=LAST,page=1,offset=1000)
    r=fetch(ROUTE+'?'+urlencode(q))
    assert r['status']=='1' and 0<len(r['result'])<1000
    assert all(x['topics'][0]==TRANSFER and x['topics'][2][-40:]==DISPERSE[2:] for x in r['result'])
    save(path,r['result']);return r['result']


def scout(day):
    path=WORK/(str(day)+'.scout.json.gz')
    if path.is_file():
        return get(path)
    base=dict(methods=METHOD,to_address_hashes_to_include=DISPERSE,transaction_types='CONTRACT_INTERACTION')
    start=datetime.combine(day,midnight.min)
    intervals=[(start,start+timedelta(days=1))]
    rows=[]
    while intervals:
        lo,hi=intervals.pop()
        times=dict(age_from=lo.isoformat()+'Z',age_to=hi.isoformat()+'Z')
        for i in range(6):
            try:
                r=fetch(SCOUT+'?'+urlencode({**base,**times}))
                assert isinstance(r['items'],list)
                break
            except (KeyError,ValueError,subprocess.SubprocessError):
                if i==5: raise
                time.sleep(i+1)
        # Avoid explorer cursor ambiguity. Split time until every response is exhaustive.
        if r['next_page_params']:
            middle=lo+(hi-lo)/2
            assert (hi-lo).total_seconds()>1
            intervals.extend([(lo,middle),(middle,hi)])
            continue
        for item in r['items']:
            if not lo<=datetime.fromisoformat(item['timestamp'].rstrip('Z'))<hi:continue
            assert item['to']['hash'].lower()==DISPERSE and item['method']=='disperseToken'
            if item['internal_transaction_index'] is None:
                rows.append(dict(hash=item['hash'],status=item['status'],block=item['block_number'],
                                 txIndex=item['transaction_index'],timestamp=item['timestamp']))
    assert len({x['hash'] for x in rows})==len(rows)
    save(path,rows)
    return rows


def decode(data):
    if not data.startswith(METHOD) or len(data)<10+192:return None
    body=bytes.fromhex(data[10:])
    def word(i):return body[i:i+32]
    if '0x'+word(0)[12:].hex()!=USDC:return None
    def array(offset):
        at=int.from_bytes(word(offset),'big'); count=int.from_bytes(word(at),'big')
        assert len(body)>=at+32*(count+1)
        return [word(at+32*i) for i in range(1,count+1)]
    return ['0x'+v[12:].hex() for v in array(32)],[int.from_bytes(v,'big') for v in array(64)]


def assemble(hashes):
    rows=[]; raw=[];failed=[]
    for h in hashes:
        tx,r=get(WORK/(h+'.json.gz'))
        if tx['to']!=DISPERSE:continue
        params=decode(tx['input'])
        if params is None:continue
        addresses,values=params
        rec=dict(block=int(tx['blockNumber'],16),txIndex=int(tx['transactionIndex'],16),hash=h,
                 caller=tx['from'],blockHash=tx['blockHash'],keys=list(dict.fromkeys(addresses)),legs=len(addresses))
        raw.append([tx,r])
        if int(r['status'],16)==0:
            failed.append(rec)
            continue
        assert len(values)>=len(addresses)
        transfers=[('0x'+k['topics'][1][-40:],'0x'+k['topics'][2][-40:],int(k['data'],16))
                   for k in r['logs'] if k['address']==USDC and k['topics'][0]==TRANSFER]
        assert transfers==[(tx['from'],DISPERSE,sum(values[:len(addresses)]))]+[
            (DISPERSE,a,v) for a,v in zip(addresses,values)]
        rows.append(rec)
    rows.sort(key=lambda r:(r['block'],r['txIndex']))
    failed.sort(key=lambda r:(r['block'],r['txIndex']))
    return rows,raw,failed


def main():
    logs=inflows()
    incoming={r['transactionHash'] for r in logs}
    ensure(incoming)
    if 'discover' in sys.argv:
        rows,_,_=assemble(incoming)
        (OUT/'queries.json').write_text(json.dumps(rows))
        print(len(rows),collections.Counter(len(r['keys']) for r in rows),flush=True)
        return
    with cf.ThreadPoolExecutor(6) as pool:
        days=list(pool.map(scout,[BEGIN+timedelta(days=i) for i in range((END-BEGIN).days)]))
    direct=[x for day in days for x in day]
    # Download every indexed call, not just logged deposits, to include failed transactions.
    allhashes={x['hash'] for x in direct}
    ensure(allhashes,inputs_only=True)
    qualifying=set()
    for h in allhashes:
        path=WORK/(h+'.json.gz')
        tx=get(path)[0] if path.exists() else get(WORK/(h+'.input.gz'))
        if tx['to']==DISPERSE and decode(tx['input']) is not None: qualifying.add(h)
    ensure(qualifying)
    rows,raw,failed=assemble(qualifying)
    by_hash={x['hash']:x for x in direct}
    assert len(by_hash)==len(direct)
    for tx,receipt in raw:
        indexed=by_hash[tx['hash']]
        assert int(tx['blockNumber'],16)==indexed['block'] and int(tx['transactionIndex'],16)==indexed['txIndex']
        assert bool(int(receipt['status'],16))==(indexed['status']=='success')
    assert {r['hash'] for r in rows}=={r['hash'] for r in assemble(incoming)[0]}
    save(OUT/'source-transactions-and-receipts.json.gz',raw)
    save(OUT/'all-direct-index.json.gz',direct)
    (OUT/'queries.json').write_text(json.dumps(rows))
    (OUT/'failed.json').write_text(json.dumps(failed))
    print(len(direct),len(rows),len(failed),collections.Counter(len(r['keys']) for r in rows),flush=True)

if __name__=='__main__':
    main()
