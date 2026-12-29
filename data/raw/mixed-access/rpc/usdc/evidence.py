"""Retrieve historical mainnet logs and verify blacklist state independently with eth_call."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from lifecycle import TOKEN,quantity
HERE=Path(__file__).parent
SIGNATURES=[json.loads((HERE/f'0-{i}.json').read_text())['result'][0]['topics'][0] for i in (0,1,2)]
LO,HI=6000000,23264565
PUBLISHED_AT=22606142
def rpc(url,method,params):
    data=json.dumps(dict(jsonrpc='2.0',id=1,method=method,params=params)).encode()
    for attempt in range(4):
        try:
            headers={'content-type':'application/json','user-agent':'Ethereum research verification'}
            msg=json.load(urlopen(Request(url,data,headers),timeout=35))
            if 'error' in msg:raise ValueError(msg['error'])
            return msg['result']
        except (OSError,ValueError) as e:
            if ('range' in str(e) or attempt==3):raise
            time.sleep(0.5*(2**attempt))
def snapshot_checks():
    updates=json.loads((HERE/'updates.json').read_text())
    freeze=json.loads((HERE/'initial.json').read_text()); final=json.loads((HERE/'final.json').read_text())
    known={TOKEN,'0x'+'00'*20,'0xd152f549545093347a162dce210e7293f1452150'}
    known.update('0x'+r['topics'][1][-40:] for r in json.loads((HERE/'canonical-events.json').read_text())
                 if r['topics'][0] in SIGNATURES[:2] and quantity(r['blockNumber'])<=HI)
    # Multicall3 aggregate: one tuple (USDC, isBlacklisted(address)) for every account.
    def word(n):return n.to_bytes(32,'big')
    def call_many(block,accounts,endpoint):
        header=b''; chunks=b''
        for a in accounts:
            header+=word(32*len(accounts)+len(chunks))
            arg=bytes.fromhex('fe575a87')+word(int(a,16))
            chunks+=word(int(TOKEN,16))+word(64)+word(len(arg))+arg.ljust(64,b'\0')
        payload='0x252dba42'+(word(32)+word(len(accounts))+header+chunks).hex()
        data=bytes.fromhex(rpc(endpoint,'eth_call',[dict(to='0xca11bde05977b3631167028862be2a173976ca11',data=payload),hex(block)])[2:])
        def num(offset):return int.from_bytes(data[offset:offset+32],'big')
        assert num(0)==block and num(32)==64 and num(64)==len(accounts)
        result={}
        for j,a in enumerate(accounts):
            at=96+num(96+j*32); assert num(at)==32 and num(at+32) in (0,1);result[a]=bool(num(at+32))
        return result
    batches=[];keys=sorted(known)
    state=set(freeze)
    jobs=[(PUBLISHED_AT,state.copy(),keys),(HI,set(final),keys)]
    for b in sorted({u['block'] for u in updates}):
        gr=[u for u in updates if u['block']==b]
        for u in gr:
            if u['add']:state.add(u['address'])
            else:state.discard(u['address'])
        jobs.append((b,state.copy(),sorted({u['address'] for u in gr})))
    for ep in ['https://eth-mainnet.public.blastapi.io','https://eth.api.pocket.network']:
        for b,st,addresses in jobs:
            for i in range(0,len(addresses),80):
                ids=addresses[i:i+80]
                batches.append((b,ids,{a:a in st for a in ids},ep))
    cache=HERE/'archive-batches';cache.mkdir(exist_ok=True)
    def task(t):
        b,ids,expected,ep=t;f=cache/(f"{ep.split('/')[2]}-{b}-"+__import__('hashlib').sha256(','.join(ids).encode()).hexdigest()[:12]+'.json')
        got=json.loads(f.read_text()) if f.exists() else call_many(b,ids,ep)
        assert got==expected,(b,ep,got,expected);f.write_text(json.dumps(got));return dict(block=b,source=ep,outcome=got)
    with ThreadPoolExecutor(5) as tp: results=list(tp.map(task,batches))
    def check_self(t):
        b,ep=t
        return dict(block=b,source=ep,self=bool(int(rpc(ep,'eth_call',[{'to':TOKEN,'data':'0xfe575a87'+TOKEN[2:].rjust(64,'0')},hex(b)]),16)))
    with ThreadPoolExecutor(4) as tp: selfrows=list(tp.map(check_self,[(b,ep) for b in [12317813,12317814,18963715,18963716] for ep in ['https://eth-mainnet.public.blastapi.io','https://eth.api.pocket.network']]))
    assert all(r['self']==(r['block']>=12317814) for r in selfrows)
    (HERE/'archive-calls.json').write_text(json.dumps(dict(snapshots=results,proxy_upgrades=selfrows),indent=2)+'\n');print('archive records',len(results),'x',len(keys),'addresses, upgrade self verified')
if __name__=='__main__':
    import sys
    if sys.argv[1:]!=['calls']:raise SystemExit('usage: evidence.py calls')
    snapshot_checks()
