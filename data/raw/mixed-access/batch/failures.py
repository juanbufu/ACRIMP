"""Include only per-recipient blacklist reads reached before a failed payout."""
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from Crypto.Hash import keccak
from acquire import OUT, WORK, USDC, DISPERSE, fetch, get, save


def trace(h, tracer):
    suffix={'callTracer':'.trace.gz','prestateTracer':'.prestate.gz'}[tracer]
    path=WORK/(h+suffix)
    if path.exists():return get(path)
    req=dict(jsonrpc='2.0',id=1,method='debug_traceTransaction',params=[h,{'tracer':tracer}])
    for url in ('https://eth.drpc.org','https://ethereum-rpc.publicnode.com','https://eth.api.pocket.network'):
        rsp=fetch(url,req)
        if 'result' in rsp:
            save(path,rsp['result'])
            return rsp['result']
    raise RuntimeError(h)


def slot_9(address):
    key=bytes.fromhex(address[2:].zfill(64))+(9).to_bytes(32,'big')
    return '0x'+keccak.new(digest_bits=256,data=key).hexdigest()


def failed(row):
    h=row['hash']
    tree=trace(h,'callTracer')
    assert tree['to']==DISPERSE and tree['from']==row['caller'] and tree.get('error')
    calls=tree.get('calls',[])
    assert not calls or calls[0]['to']==USDC and calls[0]['input'][:10]=='0x23b872dd'
    addresses=[]
    details=[]
    slots={}
    for i,c in enumerate(calls[1:]):
        assert c['to']==USDC and c['input'][:10]=='0xa9059cbb'
        addr='0x'+c['input'][34:74]
        if c.get('error'):
            assert i==len(calls)-2
            ps=trace(h,'prestateTracer')
            slots=ps[USDC]['storage']
            if addr in (DISPERSE,row['caller']) and addr not in addresses:
                raise ValueError('terminal receiver overlaps funding address; needs opcode trace')
            if slot_9(addr) not in slots:continue
        addresses.append(addr)
        details.append(dict(addr=addr,error=c.get('error'),packed_storage_read=(slot_9(addr) in slots if slots else None)))
    info=dict(**row,attempted_keys=list(dict.fromkeys(addresses)),attempted_legs=len(addresses),
              reason=tree.get('revertReason',tree['error']),call_count=len(calls))
    return info,dict(hash=h,callTrace=tree,failed_receiver_proof=details,packed_storage_slots=slots)


def main():
    calls=json.loads((OUT/'failed.json').read_text())
    with ThreadPoolExecutor(5) as pool:
        computed=list(pool.map(failed,calls))
    failures=[r for r,_ in computed]
    save(OUT/'failed-execution-traces.json.gz',[t for _,t in computed])
    (OUT/'failed-read-coverage.json').write_text(json.dumps(failures))
    rows=json.loads((OUT/'queries.json').read_text())
    for r in rows:r['result']='success'
    for f in failures:
        if f['attempted_keys']:
            rows.append(dict(block=f['block'],txIndex=f['txIndex'],hash=f['hash'],caller=f['caller'],
                             blockHash=f['blockHash'],keys=f['attempted_keys'],legs=f['attempted_legs'],result='failed_prefix'))
    rows.sort(key=lambda r:(r['block'],r['txIndex']))
    (OUT/'queries-attempted.json').write_text(json.dumps(rows))
    print(len(calls),'failed, reached #recv',Counter(len(f['attempted_keys']) for f in failures),len(rows),'total attempts with reads')
if __name__=='__main__':main()
