"""Compare sampled SQD call sequences to an independent callTracer, including getters."""
import collections
import concurrent.futures
import gzip
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
REGISTRY = "0x00000000fc6c5f01fc30151999387bb99a9f489b"
URL = "https://optimism.drpc.org"

def flatten(frame,path=()):
    if frame.get('to','').lower()==REGISTRY:
        yield (path,frame['from'].lower(),frame['input'].lower(),frame.get('output','0x').lower(),bool(frame.get('error')))
    for i,child in enumerate(frame.get('calls',[])):
        yield from flatten(child,path+(i,))

def check(sample):
    tx,expected=sample
    req=dict(jsonrpc='2.0',id=1,method='debug_traceTransaction',params=[tx,dict(tracer='callTracer')])
    r=subprocess.run(['curl','--compressed','--retry','2','--max-time','25','-fsSL','-H','Content-Type: application/json','-d',json.dumps(req),URL],capture_output=True)
    if r.returncode:raise RuntimeError(r.stderr[:160])
    reply=json.loads(r.stdout)
    if 'result' not in reply:raise ValueError(reply)
    observed=list(flatten(reply['result']))
    assert expected==observed, tx
    return dict(tx=tx,registry_frames=len(observed),selectors=[x[2][:10] for x in observed])

def main():
    blocks=[json.loads(l) for l in gzip.open(HERE/'call-census.jsonl.gz')]
    groups={}
    for b in blocks:
        for tx in b['transactions']:
            frames=[t for t in b['traces'] if t['transactionIndex']==tx['transactionIndex']]
            groups[tx['hash']]=sorted((tuple(t['traceAddress']),t['action']['from'],t['action']['input'],t['result']['output'] or '0x',bool(t['error'])) for t in frames)
    # First transaction by block order for each selector/success combination.
    seen=set(); samples=[]
    for tx,items in groups.items():
        features={(x[2][:10],x[-1]) for x in items}
        if features-seen:samples.append((tx,items))
        seen.update(features)
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        results=list(pool.map(check,samples))
    out=dict(source=URL,method='debug_traceTransaction/callTracer',sampling='first transaction introducing each selector/error combination, ordered window',transactions=results)
    (HERE/'call-sample-audit.json').write_text(json.dumps(out,indent=2)+'\n')
    print(len(results),sum(r['registry_frames'] for r in results))
if __name__=='__main__':main()
