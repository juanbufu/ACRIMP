"""Independent event-state replay and end-of-window eth_call verification."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
from initial import CONTRACT, URL, REGISTER, TRANSFER, address, rpc

HERE=Path(__file__).resolve().parent
START,END=111905050,112034649
RECOVER='0xf6891c84a6c6af32a6d052172a8acc4c631b1d5057ffa2bc1da268b6938ea2da'
CHANGE='0x8e700b803af43e14651431cd73c9fe7d11b131ad797576a70b893ce5766f65c3'

def verify(keys):
    """One archival eth_call to Multicall3 per group; it CALLs IdRegistry.idOf for every key."""
    u=lambda n:n.to_bytes(32,'big')
    args=[]
    for key in keys:
        child=bytes.fromhex('d94fe832')+bytes.fromhex(key[2:]).rjust(32,b'\0')
        args.append(bytes.fromhex(CONTRACT[2:]).rjust(32,b'\0')+u(0)+u(96)+u(len(child))+child.ljust(64,b'\0'))
    offsets=[]
    offset=32*len(args)
    for arg in args:
        offsets.append(u(offset))
        offset+=len(arg)
    body=u(32)+u(len(keys))+b''.join(offsets+args)
    mc='0xca11bde05977b3631167028862be2a173976ca11'
    call=dict(to=mc,data='0x82ad56cb'+body.hex())
    raw=bytes.fromhex(rpc('eth_call',[call,hex(END)])['result'][2:])
    read=lambda off:int.from_bytes(raw[off:off+32],'big')
    assert read(0)==32 and read(32)==len(keys)
    result={}
    for i,key in enumerate(keys):
        offset=64+read(64+i*32)
        assert read(offset)==1 and read(offset+32)==64 and read(offset+64)==32
        result[key]=read(offset+96)
    return result

def main():
    state=json.loads(gzip.decompress((HERE/'initial.json.gz').read_bytes()))
    candidate=dict(state)
    owners={fid:addr for addr,fid in state.items()}
    logs=json.loads(gzip.decompress((HERE/'trace-logs.json.gz').read_bytes()))
    written,touched,events=set(),set(),Counter()
    previous=(START-1,-1)
    for row in logs:
        clock=(int(row['blockNumber'],16),int(row['logIndex'],16))
        assert previous<clock and START<=clock[0]<=END and row['address']==CONTRACT and not row['removed']
        previous=clock
        topics=row['topics']
        if topics[0]==REGISTER:
            addr,fid=address(topics[1]),int(topics[2],16)
            assert addr not in state and fid not in owners
            state[addr],owners[fid]=fid,addr
            written.add(addr)
            events['Register']+=1
        elif topics[0]==TRANSFER:
            old,new,fid=address(topics[1]),address(topics[2]),int(topics[3],16)
            assert state.pop(old)==fid and owners[fid]==old and new not in state
            written.update([old,new])
            state[new],owners[fid]=fid,new
            events['Transfer']+=1
        elif topics[0]==RECOVER:
            old,new,fid=address(topics[1]),address(topics[2]),int(topics[3],16)
            assert state[old]==fid and new not in state and owners[fid]==old
            events['Recover_before_Transfer']+=1
        elif topics[0]==CHANGE:
            fid=int(topics[1],16)
            touched.add(owners[fid])
            events['ChangeRecoveryAddress']+=1
        else:
            raise ValueError(topics[0])
    touched.update(written)
    trace=HERE/'trace.jsonl.gz'
    n_queries=0
    for line in gzip.open(trace,'rt'):
        row=json.loads(line)
        assert [candidate.get(key,0) for key in row['q']]==row['expected']
        n_queries+=len(row['q'])
        touched.update(row['q'])
        for key,fid in row['writes']:
            if fid: candidate[key]=fid
            else: candidate.pop(key,None)
    assert candidate==state
    historical={}
    keys=sorted(touched)
    batches=[keys[i:i+80] for i in range(0,len(keys),80)]
    with ThreadPoolExecutor(2) as pool:
        for batch in pool.map(verify,batches):
            historical.update(batch)
    assert {key:state.get(key,0) for key in keys}==historical
    root=rpc('eth_getBlockByNumber',[hex(END),False])['result']
    encoded=json.dumps(state,sort_keys=True,separators=(',',':')).encode()
    digest=hashlib.sha256(encoded).hexdigest()
    report=dict(
        archive_call_path='eth_call → Multicall3.aggregate3 (all must succeed) → IdRegistry.idOf for each touched key',chain_id=10,contract=CONTRACT,initial=START-1,end=END,block_hash=root['hash'],
        block_state_root=root['stateRoot'],events=events,total_logs=len(logs),event_transactions=len({x['transactionHash'] for x in logs}),
        final_keys=len(state),final_sha256_compact_sorted_json=digest,written_keys=len(written),
        trace_key_reads_checked=n_queries,trace_end_matches_independent_event_replay=True,historical_rpc=URL,
        checked_addresses=len(keys),checks_zero=sum(v==0 for v in historical.values()),historical_results=historical,
        scope='All distinct written keys plus change-recovery owner keys and all queries from trace.jsonl.gz. Historical eth_call results excluding native trie proof.')
    (HERE/'end-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print({k:v for k,v in report.items() if k not in {'historical_results','scope'}},flush=True)

if __name__=='__main__': main()
