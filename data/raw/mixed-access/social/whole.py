"""Complete one on-chain migration entrypoint, using the actual pause and migration phase."""
from urllib.parse import urlencode
import collections,gzip,json,subprocess
from replay import HERE,REGISTRY,SELECTOR,decode
from audit import rpc

MIG='0xe4a25c0c2cbe89d6ad8b64c61a7dbdd20d1f781f6023f1ab94ebb7fe0aef6ab8'
PAUSE='0x62e78cea01bee320cd4e420270b5ea74000d11b0c9f74754ebdbfc544b05a258'
UNPAUSE='0x5db9ee0a495bf2e6ff9c91a7834c1ba4fdd244a5e8aa4e537bd38aeae4b073aa'
def run():
    # These 2-second OP blocks include closure (migratedAt + 24h grace).
    a,b=111816351,111949000
    pauses_path=HERE/'migration-pauses.json'
    if not pauses_path.exists():
        history=[]
        for lo in range(a,b+1,8000):
            history.extend(rpc('eth_getLogs',[dict(address=REGISTRY, fromBlock=hex(lo),toBlock=hex(min(lo+7999,b)),topics=[[MIG,PAUSE,UNPAUSE]])])['result'])
        pauses_path.write_text(json.dumps(history,indent=2))
    phase=json.loads(pauses_path.read_text())
    assert [r['topics'][0] for r in phase]==[PAUSE,MIG,UNPAUSE]
    deadline=int(phase[1]['topics'][1],16)+86400
    assert rpc('eth_getBlockByNumber',[hex(b),False])['result']['timestamp'] and int(rpc('eth_getBlockByNumber',[hex(b),False])['result']['timestamp'],16)>deadline
    unpause=int(phase[2]['blockNumber'],16)
    known=[]
    for i in range(1,10):
        known.extend(json.loads(gzip.decompress((HERE/f'migrate-page-{i}.json.gz').read_bytes()))['result'])
    idset={r['hash'] for r in known}
    pivot=int(known[-1]['blockNumber'])
    params=dict(filter='to',block_number=unpause+1,index=0)
    extras=[];last=None
    while last is None or last>pivot+250:
        file=HERE/f"phase-end-{params['block_number']}-{params['index']}.json.gz"
        if not file.exists():
            u=f'https://optimism.blockscout.com/api/v2/addresses/{REGISTRY}/transactions?'+urlencode(params)
            raw=subprocess.check_output(['curl','-fsSL','--retry','4','--max-time','50',u])
            assert isinstance(json.loads(raw)['items'],list);file.write_bytes(gzip.compress(raw,mtime=0))
        p=json.loads(gzip.decompress(file.read_bytes()))
        for r in p['items']:
            if r['hash'] not in idset:
                extras.append(dict(hash=r['hash'],timeStamp=r['timestamp'],blockNumber=r['block_number'],transactionIndex=r['position'],
                   to=r['to']['hash'].lower(),**{'from':r['from']['hash'].lower()},input=r['raw_input'], isError='0' if r['status']=='ok' else '1'))
                idset.add(r['hash'])
        last=p['items'][-1]['block_number'];nxt=p['next_page_params'];params=dict(filter='to',block_number=nxt['block_number'],index=nxt['index'])
        print('v2 latest page down to',last,flush=True)
    # The remaining small gap is easier to audit from canonical OP blocks than by explorer offset.
    from concurrent.futures import ThreadPoolExecutor
    gap=HERE/f'gap-{pivot}-{last}.json.gz'
    if not gap.exists():
        def gather(height):
            block=rpc('eth_getBlockByNumber',[hex(height),True])['result']
            return [dict(hash=r['hash'],blockNumber=height,transactionIndex=int(r['transactionIndex'],16),
                         timeStamp=int(block['timestamp'],16),input=r['input'],to=r['to'],**{'from':r['from']},
                         isError='0' if int(rpc('eth_getTransactionReceipt',[r['hash']])['result']['status'],16)==1 else '1')
                    for r in block['transactions'] if r.get('to')==REGISTRY]
        with ThreadPoolExecutor(6) as ex:
            gaprows=[r for rows in ex.map(gather,range(pivot,last+1)) for r in rows]
        gap.write_bytes(gzip.compress(json.dumps(gaprows,separators=(',',':')).encode(),mtime=0))
    for r in json.loads(gzip.decompress(gap.read_bytes())):
        if r['hash'] not in idset:
            extras.append(r);idset.add(r['hash'])
    seq=sorted([r for r in known+extras if r['input'][:10]==SELECTOR],key=lambda r:(int(r['blockNumber']),int(r['transactionIndex'])))
    assert len(seq)==len({r['hash'] for r in seq})
    qs=[len(decode(r)) for r in seq]
    output=dict(total=len(seq),histogram=dict(sorted(collections.Counter(qs).items())),registered=sum(qs),
        size_changes=sum(x!=y for x,y in zip(qs,qs[1:])),nonsize200=[dict(index=i,tx=r['hash'],q=q,block=int(r['blockNumber'])) for i,(r,q) in enumerate(zip(seq,qs)) if q!=200],first=seq[0]['hash'],last=seq[-1]['hash'],last_block=int(seq[-1]['blockNumber']),scope='all direct transactions of this entrypoint, full allowed migration phase',
        paused_at=a,unpaused_at=unpause,possible_grace_end=deadline,other_direct_methods=dict(collections.Counter(r['input'][:10] for r in known+extras if r['input'][:10]!=SELECTOR)))
    secondary=[r for r in known+extras if r['input'][:10]=='0x55c5b358']
    sizes=[]
    for r in secondary:
        words=[int(r['input'][k:k+64],16) for k in range(10,len(r['input']),64)]
        assert r['isError']=='0' and words[0]==32 and len(words)==2+3*words[1]
        sizes.append(words[1])
    output['per_item_recovery_variant']={'batches':len(secondary),'histogram':dict(collections.Counter(sizes))}
    (HERE/'whole-migration.json').write_text(json.dumps(output,indent=2)+'\n')
    (HERE/'whole-inputs.jsonl.gz').write_bytes(gzip.compress(''.join(json.dumps(dict(tx=r['hash'],block=int(r['blockNumber']),index=int(r['transactionIndex']),q=q,bindings=[(fid,'0x'+k.hex()) for fid,k in decode(r)]),separators=(',',':'))+'\n' for r,q in zip(seq,qs)).encode(),mtime=0))
    print(output)
if __name__=='__main__':run()
