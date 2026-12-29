"""Independent fourth-quarter holdout using the June–August capture and trace checks."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta, timezone, datetime
import json
from pathlib import Path
import sys

OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(OUT.parent/'batch'))
import acquire
acquire.OUT=OUT
acquire.WORK=OUT.parents[3]/'work/mixed-batch-q4'
acquire.WORK.mkdir(parents=True,exist_ok=True)
acquire.BEGIN,acquire.END=date(2025,10,1),date(2026,1,1)
acquire.FIRST,acquire.LAST=23479244,24136052
import failures


def boundaries():
    rows=[]
    for block in (acquire.FIRST-1,acquire.FIRST,acquire.LAST,acquire.LAST+1):
        req=dict(jsonrpc='2.0',id=1,method='eth_getBlockByNumber',params=[hex(block),False])
        for ep in ('https://rpc.mevblocker.io','https://eth.api.pocket.network','https://eth.drpc.org'):
            try:
                v=acquire.fetch(ep,req)['result'];assert int(v['number'],16)==block
                break
            except Exception:continue
        else:raise RuntimeError(block)
        rows.append(dict(block=block,timestamp=int(v['timestamp'],16),hash=v['hash']))
    dates=[datetime.fromtimestamp(r['timestamp'],timezone.utc).date() for r in rows]
    assert dates==[date(2025,9,30),date(2025,10,1),date(2025,12,31),date(2026,1,1)]
    (OUT/'utc-boundaries.json').write_text(json.dumps(rows,indent=2)+'\n')


def prepare_receipts():
    incoming={r['transactionHash'] for r in acquire.inflows()}
    acquire.ensure(incoming)
    rows=acquire.assemble(incoming)[0]
    print('successful direct requests from incoming-log discovery',len(rows),flush=True)


def main():
    with ThreadPoolExecutor(8) as pool:
        jobs=[pool.submit(prepare_receipts),pool.submit(boundaries)]
        jobs.extend(pool.submit(acquire.scout,acquire.BEGIN+timedelta(days=i)) for i in range((acquire.END-acquire.BEGIN).days))
        for j in jobs:j.result()
    acquire.main()
    failures.main()

if __name__=='__main__':main()
