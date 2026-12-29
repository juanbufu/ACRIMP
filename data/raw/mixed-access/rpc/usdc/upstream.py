"""Refetch the small original explorer receipts used by lifecycle.py."""
import json
import subprocess
from pathlib import Path
from urllib.parse import urlencode
from lifecycle import TOKEN
D=Path(__file__).parent
ROUTE='https://api.routescan.io/v2/network/mainnet/evm/1/etherscan/api'
BLOCKSCOUT='https://eth.blockscout.com/api/v2'
TOPICS=['0xffa4e6181777692565cf28528fc88fd1516ea86b56da075235fa575af6a4b855',
        '0x117e3210bb9aa7d9baff172026820255c6f6c30ba8999d1c2fd88e2848137c4e',
        '0xbc7cd75a20ee27fd9adebab32041f755214dbc6bffa90cc0225b39da2e5c2d3b']
def save(url,file):
    res=subprocess.run(['curl','-fsSL','--retry','3',url],capture_output=True,text=True,check=True)
    data=json.loads(res.stdout)
    if 'status' in data and 'result' in data:assert data['status']=='1' and len(data['result'])<1000
    (D/file).write_text(json.dumps(data)+'\n')
if __name__=='__main__':
    for i,sig in enumerate(TOPICS):
        qs=urlencode(dict(module='logs',action='getLogs',address=TOKEN,fromBlock=0,toBlock=23300000,
                          topic0=sig,page=1,offset=1000))
        save(ROUTE+'?'+qs,f'0-{i}.json')
    save(BLOCKSCOUT+'/addresses/'+TOKEN,'proxy.json')
    creation=json.loads((D/'proxy.json').read_text())['creation_transaction_hash']
    save(BLOCKSCOUT+'/transactions/'+creation,'deployment.json')
    for event in json.loads((D/'0-2.json').read_text())['result']:
        block=int(event['blockNumber'],16)
        if block in (12317814,18963716):
            name='migration.trace.json' if block==18963716 else 'v21.trace.json'
            save(BLOCKSCOUT+'/transactions/'+event['transactionHash']+'/raw-trace',name)
