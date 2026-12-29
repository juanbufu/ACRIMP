"""Supplement the dual RPC sweep with a separately indexed log history."""
import json,urllib.request,urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from replay import TOKEN,START,END,SIGNATURES,quantity
def run(i):
    name=Path(f'routescan-{i}.json')
    if name.exists(): return json.loads(name.read_text())['reply']['result']
    qs=urllib.parse.urlencode(dict(module='logs',action='getLogs',address=TOKEN,fromBlock=START,toBlock=END,topic0=SIGNATURES[i],page=1,offset=1000))
    url='https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api?'+qs
    msg=json.load(urllib.request.urlopen(url,timeout=20))
    assert msg['status']=='1' and isinstance(msg['result'],list) and len(msg['result'])<1000
    name.write_text(json.dumps(dict(url=url,reply=msg))+'\n')
    return msg['result']
with ThreadPoolExecutor(3) as pool: lists=list(pool.map(run,range(3)))
assert not lists[2]
print('indexed',list(map(len,lists)))
if Path('updates.json').exists():
    key=lambda r,i:(quantity(r['blockNumber']),quantity(r['transactionIndex']),quantity(r['logIndex']),r['transactionHash'],'0x'+r['topics'][1][-40:],i==0)
    assert sorted(key(r,i) for i,ls in enumerate(lists[:2]) for r in ls)==sorted((r['block'],r['tx_index'],r['log_index'],r['tx'],r['address'],r['add']) for r in json.load(open('updates.json')))
    print('matches chain receipts')
