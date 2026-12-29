"""Rebuild Farcaster idOf at the last block before the daily pilot."""
import gzip
import json
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'mixed-access/social'
URL = 'https://mainnet.optimism.io'
CONTRACT = '0x00000000fc6c5f01fc30151999387bb99a9f489b'
START, TAIL, END = 111816351, 111897737, 111905049
REGISTER = '0xf2e19a901b0748d8b08e428d0468896a039ac751ec4fec49b44b7b9c28097e45'
RESET = '0x8b4b4c6da5b89da518fb865149e01ad2863b48861a8b952e11645f663959fa70'
TRANSFER = '0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
ZERO = '0x' + '00' * 20

def rpc(method, args):
    req = json.dumps(dict(jsonrpc='2.0', id=1, method=method, params=args))
    raw = subprocess.check_output(['curl', '-fsSL', '--compressed', '--retry', '2', '--max-time', '25',
        '-H', 'Content-Type: application/json', '--data', req, URL])
    return json.loads(raw)

def compact_log(row):
    assert row['address'].lower() == CONTRACT and not row['removed']
    return [int(row['blockNumber'],16), int(row['logIndex'],16), row['transactionHash'], row['topics'], row['data']]

def pull(span):
    lo, hi = span
    result = rpc('eth_getLogs', [dict(address=CONTRACT, fromBlock=hex(lo), toBlock=hex(hi))])
    if 'result' not in result or len(result['result']) >= 10000:
        assert lo < hi, result.get('error')
        mid = (lo+hi)//2
        return pull((lo,mid)) + pull((mid+1,hi))
    return [compact_log(x) for x in result['result']]

def logs():
    paths = sorted((tuple(map(int,p.name.split('.')[0].split('-'))),p) for p in (PREVIOUS/'events').glob('*.json.gz'))
    cursor = START
    for (lo,hi),p in paths:
        assert lo == cursor
        for row in json.loads(gzip.decompress(p.read_bytes())):
            assert lo <= row[0] <= hi
            yield row
        cursor = hi+1
    assert cursor == TAIL
    store = HERE/'initial-tail-logs.json.gz'
    if not store.exists():
        spans = [(lo, min(lo+509,END)) for lo in range(TAIL,END+1,510)]
        with ThreadPoolExecutor(5) as pool:
            tail = [row for batch in pool.map(pull,spans) for row in batch]
        store.write_bytes(gzip.compress(json.dumps(tail,separators=(',',':')).encode(),mtime=0))
    for row in json.loads(gzip.decompress(store.read_bytes())):
        assert TAIL <= row[0] <= END
        yield row

def address(topic):
    assert topic[:26]=='0x'+'0'*24
    return '0x'+topic[-40:]

def main():
    by_key, by_fid, reset_addresses = {}, {}, []
    counts, tail_counts = Counter(), Counter()
    previous = (START-1,-1)
    neutral = set(json.loads((PREVIOUS/'rpc-audit.json').read_text())['other_prelaunch_topics'])
    neutral.update(x['topics'][0] for x in json.loads((PREVIOUS/'migration-pauses.json').read_text()))
    neutral.add('0x562044dce594b5c0ac495e6cf3717dbef4dcc96bf978ff452457bfccd68a4eed')
    for height,index,tx,topics,data in logs():
        assert (height,index)>previous
        previous=(height,index)
        event=topics[0]
        counts[event]+=1
        if height>=TAIL: tail_counts[event]+=1
        if event==REGISTER:
            a, fid = address(topics[1]), int(topics[2],16)
            assert a not in by_key and fid not in by_fid and fid>0
            by_key[a], by_fid[fid] = fid,a
        elif event==RESET:
            fid=int(topics[1],16)
            a=by_fid.pop(fid,None)
            if a is not None:
                assert by_key.pop(a)==fid
                reset_addresses.append(a)
            else:
                assert ZERO not in by_key
        elif event==TRANSFER:
            old,new,fid=address(topics[1]),address(topics[2]),int(topics[3],16)
            assert by_fid[fid]==old and by_key.pop(old)==fid and new not in by_key
            by_key[new],by_fid[fid]=fid,new
        else:
            assert event in neutral, (height,tx,event)
    assert len(by_fid)==len(by_key)
    encoded = json.dumps(by_key,separators=(',',':'),sort_keys=True).encode()
    (HERE/'initial.json.gz').write_bytes(gzip.compress(encoded,mtime=0))
    print('state ready',len(by_key),'resets',len(reset_addresses),flush=True)
    keys=sorted(by_key)
    picks = sorted(set([keys[(j*(len(keys)-1))//16] for j in range(17)] + reset_addresses + [ZERO]))
    def check(key):
        data='0xd94fe832'+key[2:].zfill(64)
        raw=rpc('eth_call', [dict(to=CONTRACT,data=data), hex(END)])['result']
        assert int(raw,16)==by_key.get(key,0), (key,raw,by_key.get(key))
        return dict(address=key,fid=int(raw,16))
    with ThreadPoolExecutor(6) as pool:
        checks=list(pool.map(check,picks))
    b=rpc('eth_getBlockByNumber',[hex(END),False])['result']
    assert b['hash']==json.loads((PREVIOUS/'migration-pauses.json').read_text())[-1]['blockHash']
    report=dict(chain=10,contract=CONTRACT,initial_block=END,block_hash=b['hash'],native_state_root=b['stateRoot'],
        keys=len(by_key),source='Canonical registry logs from deployment through block end, inclusive. Historical eth_call is an absence/presence spot-check, not an independently verified state proof.',
        source_spans=[dict(start=START,end=TAIL-1,files='../mixed-access/social/events/*.json.gz'),
            dict(start=TAIL,end=END,file='initial-tail-logs.json.gz')],
        event_counts=counts,tail_counts=tail_counts,reset_keys=reset_addresses,historical_checks=checks)
    (HERE/'initial-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print('audit saved',len(checks),'historical calls',flush=True)

if __name__=='__main__':
    main()
