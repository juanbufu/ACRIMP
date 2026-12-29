"""Confirm that the published six draws were awarded before the off-chain calculations."""
from concurrent.futures import ThreadPoolExecutor
import json
import pathlib
import subprocess

OUT = pathlib.Path(__file__).parent
SIG = '0x60785c409db91938793d3f74013b06843f82ea0588265495b262b016fe5323ae'
RPC = ('https://eth.api.pocket.network/','https://rpc.mevblocker.io/')
archive = json.loads((OUT/'trace.json').read_text())


def call(url, method, params):
    payload=json.dumps(dict(jsonrpc='2.0',id=1,method=method,params=params))
    data = json.loads(subprocess.check_output(['curl','--retry','2','-fsS','--max-time','30','-H','Content-Type: application/json','--data-binary',payload,url]))
    if 'result' not in data:
        raise ValueError(data)
    return data['result']


def award(d):
    stamp=d['created_at']//1000
    estimate=json.loads(subprocess.check_output(['curl','-fsSL',f'https://coins.llama.fi/block/ethereum/{stamp}']))
    end=estimate['height']+1
    for _ in range(10):
        start=end-1999
        filters=dict(fromBlock=hex(start),toBlock=hex(end),address=archive['pool'],topics=[SIG,'0x'+format(d['draw'],'064x')])
        logs=call(RPC[0],'eth_getLogs',[filters])
        if logs:
            assert len(logs)==1
            h=logs[0]['blockNumber']
            filters.update(fromBlock=h,toBlock=h)
            paired=call(RPC[1],'eth_getLogs',[filters])
            identity=lambda r:[r[k] for k in ['address','blockNumber','blockHash','transactionHash','logIndex','data','topics']]
            assert len(paired)==1 and identity(logs[0])==identity(paired[0])
            block=call(RPC[1],'eth_getBlockByNumber',[h,False])
            assert logs[0]['blockHash']==block['hash'] and int(block['timestamp'],16)<=stamp
            values = [int(logs[0]['data'][i:i+64],16) for i in range(2,len(logs[0]['data']),64)]
            assert values[2]==json.loads((OUT/'raw'/str(d['draw'])/'status.json').read_text())['meta']['numTiers']
            return dict(draw=d['draw'],start_time=stamp,estimated_head=estimate,log=logs[0],
                        block_timestamp=int(block['timestamp'],16),seconds_before_run=stamp-int(block['timestamp'],16),endpoints=RPC)
        end=start-1
    raise AssertionError(f"no award for {d['draw']}")


if __name__=='__main__':
    with ThreadPoolExecutor(4) as q:
        rows=list(q.map(award,archive['draws']))
    (OUT/'awards.json').write_text(json.dumps(rows,indent=2)+'\n')
    print([(r['draw'],r['seconds_before_run']) for r in rows])
