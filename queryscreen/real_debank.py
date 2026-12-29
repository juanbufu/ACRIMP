"""Rebuild DeBank stablecoin deposit query provenance from public execution receipts."""
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
import csv
import hashlib
import json
from pathlib import Path
import re
from urllib.request import urlopen

OUT = Path(__file__).resolve().parents[1]/'data/raw/real-access/debank'
PULLS = (3859,7405,7406)
OLD = '0x3c6923d09ec77648ca923ffb4e50251120756faa'
NEW = '0x205e94337bc61657b4b698046c3c2c5c1d2fb8f1'
USDC = '0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48'
USDT = '0xdac17f958d2ee523a2206206994597c13d831ec7'


def parse():
    attempts=[]
    for n in PULLS:
        head=json.loads((OUT/f'pr{n}.json').read_text())['head']['sha']
        source=(OUT/f'adapter-{n}.ts').read_text().lower()
        assert OLD in source and (n==3859 or NEW in source)
        symbols=json.loads((OUT/f'{n}-coreAssets.json').read_text())['ethereum']
        assert symbols['USDC'].lower()==USDC
        for c in json.loads((OUT/f'comments{n}.json').read_text()):
            msg=c['body']
            if 'Running DEBANK-CLOUD.TS adapter' not in msg:continue
            times=[int(parsedate_to_datetime(re.search(fr'{w} Date:\s*([^\n]+)',msg).group(1).strip()).timestamp()) for w in ('Start','End')]
            assert times[1]-times[0]==86400
            found=re.search(r'^\s*ethereum\s+\|\s*([^|]+)\|',msg,re.M)
            attempts.append(dict(comment_id=c['id'],execution_receipt=c['html_url'],posted_at=c['created_at'],
                source_commit=head if found else None,start_ts=times[0],end_ts=times[1],pr=n,
                recipients=[OLD] if n==3859 else [NEW,OLD],token_addresses=[USDC] if n==3859 else [USDC,USDT],
                ethereum_summary=found.group(1).strip() if found else None,ethereum_success=bool(found)))
    return sorted(attempts,key=lambda r:r['posted_at'])


def run():
    attempts=parse()
    good=[a.copy() for a in attempts if a['ethereum_success']]
    assert [len(a['recipients']) for a in good]==[1,2,2]
    def block(ts):
        p=OUT/f'block-{ts}.json'
        if not p.exists():
            p.write_bytes(urlopen(f'https://coins.llama.fi/block/ethereum/{ts}',timeout=30).read())
        d=json.loads(p.read_text())
        return d['height']
    with ThreadPoolExecutor() as ex:
        for a in good:
            a['from_block'],a['to_block']=ex.map(block,[a['start_ts']-1,a['end_ts']-1])
            a['bounds_source']='Reconstruction via published fallback time-to-height API; original SDK bounds were not logged'
    for name,data in [('attempts.json',attempts),('access.json',good)]:
        (OUT/name).write_text(json.dumps(data,indent=2)+'\n')
    history=json.loads((OUT/'history.json').read_text())
    records=[(s,d['Ethereum']['DeBank Cloud']) for s,d in history['totalDataChartBreakdown'] if 'DeBank Cloud' in d.get('Ethereum',{})]
    with (OUT/'published-daily-ethereum.csv').open('w') as f:
        w=csv.writer(f);w.writerow(('day_unix','published_combined_daily_fees'));w.writerows(records)
    print([(a['from_block'],a['to_block'],len(a['recipients'])) for a in good], 'published Ethereum days',len(records))

if __name__=='__main__':run()
