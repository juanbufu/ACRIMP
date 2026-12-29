"""USDC Q4 lists from independently read chain logs, plus Multicall archive checks."""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE=Path(__file__).resolve().parent
PREVIOUS=HERE.parent/'usdc'
sys.path.insert(0,str(PREVIOUS))
from evidence import SIGNATURES,TOKEN,rpc
from lifecycle import quantity
START,END=23479244,24136052
PROVIDERS=['https://eth.api.pocket.network','https://rpc.mevblocker.io']
def save(name,data):
    (HERE/name).write_text(json.dumps(data,indent=2)+'\n')
def chunk(t):
    lo,hi,url=t
    destination=HERE/'chunks'/f'{lo}-{hi}-{url.split("/")[2]}.json'
    if destination.exists(): return json.loads(destination.read_text())
    def collect(endpoint,width):
        rows=[]
        for a in range(lo,hi+1,width):
            p=[dict(address=TOKEN,fromBlock=hex(a),toBlock=hex(min(hi,a+width-1)),topics=[SIGNATURES])]
            rows.extend(rpc(endpoint,'eth_getLogs',p))
        return rows
    routes=([('https://mainnet.gateway.tenderly.co',8000),(url,2000),
             ('https://ethereum.public.blockpi.network/v1/rpc/public',2000)] if url==PROVIDERS[0] else
            [(url,8000),('https://ethereum.public.blockpi.network/v1/rpc/public',3000),('https://eth.drpc.org',1000),('https://cloudflare-eth.com',512),('https://eth-mainnet.g.alchemy.com/v2/demo',1000)])
    for endpoint,width in routes:
        try:
            rows=collect(endpoint,width);url=endpoint;break
        except (OSError,ValueError):
            if (endpoint,width)==routes[-1]:raise RuntimeError(f'RPC failed for {lo} through {hi}, {url}')
    assert len(rows)<1000
    out=dict(url=url,lo=lo,hi=hi,rows=rows)
    destination.write_text(json.dumps(out)+'\n')
    return out
def normalized(r):
    return (quantity(r['blockNumber']),quantity(r['transactionIndex']),quantity(r['logIndex']),
            r['transactionHash'],r['blockHash'],r['address'].lower(),tuple(r['topics']),r['data'])
def reconstruct():
    (HERE/'chunks').mkdir(exist_ok=True)
    spans=[(a,min(a+7999,END)) for a in range(START,END+1,8000)]
    with ThreadPoolExecutor(5) as pool:ranges=list(pool.map(chunk,[(a,b,url) for a,b in spans for url in PROVIDERS]))
    records=[]
    for first,second in zip(ranges[::2],ranges[1::2]):
        assert first['url']!=second['url']
        assert sorted(map(normalized,first['rows']))==sorted(map(normalized,second['rows']))
        for row in first['rows']:
            assert not row.get('removed',False) and row['address'].lower()==TOKEN
            assert first['lo']<=quantity(row['blockNumber'])<=first['hi']
            assert row['topics'][0] in SIGNATURES[:2], 'USDC implementation changed; audit it before replay'
            records.append(row)
    entries=sorted(map(normalized,records))
    assert len({r[:3] for r in entries})==len(entries)
    current=set(json.loads((HERE.parent/'usdc-september/final.json').read_text()))
    assert len(current)==250;save('initial.json',sorted(current))
    updates=[]
    for b,i,l,tx,bh,address,topics,data in entries:
        assert len(topics)==2 and topics[1].startswith('0x'+'0'*24)
        a='0x'+topics[1][-40:]
        add=topics[0]==SIGNATURES[0];changed=(a in current)!=add
        updates.append(dict(block=b,tx_index=i,log_index=l,tx=tx,address=a,add=add,origin='event',changed=changed))
        if add:current.add(a)
        else:current.discard(a)
    save('updates.json',updates);save('final.json',sorted(current))
    save('log-audit.json',dict(from_block=START,to_block=END,spans=len(spans),events=len(updates),changed=sum(r['changed'] for r in updates),
         initial=250,final=len(current),provider_set=sorted({r['url'] for r in ranges})))
    print('Q4',len(updates),'events',sum(r['changed'] for r in updates),'changes final',len(current),flush=True)
def state_checks():
    prev=json.loads((PREVIOUS/'canonical-events.json').read_text())
    updates=json.loads((HERE/'updates.json').read_text())
    known=sorted({'0x'+r['topics'][1][-40:] for r in prev if r['topics'][0] in SIGNATURES[:2]} |
         {r['address'] for r in updates+json.loads((HERE.parent/'usdc-september/updates.json').read_text())}|{TOKEN,'0x'+'0'*40,'0xd152f549545093347a162dce210e7293f1452150'})
    w=lambda n:n.to_bytes(32,'big')
    def task(t):
        b,addresses,expected,url=t
        cached=HERE/'archive-cache'/f'{url.split("/")[2]}-{b}-{addresses[0]}.json'
        if cached.exists():
            entry=json.loads(cached.read_text());assert entry['results']==expected;return entry
        head=b'';tails=b''
        for address in addresses:
            head+=w(32*len(addresses)+len(tails))
            arg=bytes.fromhex('fe575a87')+w(int(address,16))
            tails+=w(int(TOKEN,16))+w(64)+w(len(arg))+arg.ljust(64,b'\x00')
        payload='0x252dba42'+(w(32)+w(len(addresses))+head+tails).hex()
        data=bytes.fromhex(rpc(url,'eth_call',[dict(to='0xca11bde05977b3631167028862be2a173976ca11',data=payload),hex(b)])[2:])
        def num(i):return int.from_bytes(data[i:i+32],'big')
        assert num(0)==b and num(32)==64 and num(64)==len(addresses)
        got={}
        for i,k in enumerate(addresses):
            o=96+num(96+32*i)
            assert num(o)==32 and num(o+32) in (0,1)
            got[k]=bool(num(o+32))
        assert got==expected
        entry=dict(block=b,url=url,results=got)
        cached.write_text(json.dumps(entry))
        return entry
    initial=set(json.loads((HERE/'initial.json').read_text()));final=set(json.loads((HERE/'final.json').read_text()))
    jobs=[(END,known,final.copy())]
    for b in sorted({r['block'] for r in updates}):
        by_block=[r for r in updates if r['block']==b]
        for r in by_block:
            if r['add']:initial.add(r['address'])
            else:initial.discard(r['address'])
        jobs.append((b,sorted({r['address'] for r in by_block}),initial.copy()))
    params=[]
    for url in ['https://eth-mainnet.public.blastapi.io','https://eth.api.pocket.network']:
        for b,ids,state in jobs:
            for i in range(0,len(ids),60):
                part=ids[i:i+60];params.append((b,part,{a:a in state for a in part},url))
    (HERE/'archive-cache').mkdir(exist_ok=True)
    with ThreadPoolExecutor(4) as pool:observed=list(pool.map(task,params))
    save('state-audit.json',observed);print('verified',len(known),'known addresses',sum(len(r['results']) for r in observed),'total historical responses',flush=True)
def boundaries():
    blocks=[]
    for b in [START-1,START,END,END+1]:
        vals=[]
        for url in ['https://eth.api.pocket.network','https://eth.drpc.org']:
            r=rpc(url,'eth_getBlockByNumber',[hex(b),False]); vals.append([r['hash'],quantity(r['timestamp'])])
        assert vals[0]==vals[1]
        blocks.append(dict(block=b,block_hash=vals[0][0],unix_time=vals[0][1]))
    assert blocks[0]['unix_time']<1759276800<=blocks[1]['unix_time'] and blocks[2]['unix_time']<=1767225599<blocks[3]['unix_time']
    save('boundaries.json',blocks)
if __name__=='__main__':
    reconstruct();state_checks();boundaries()
